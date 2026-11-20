"""Compare order disclosures with contemporaneous markets and earlier matched windows."""
import json

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import requests

from collect_etf_order_titles import OUT, START
from study_etf_policy_events import CODES, EVENTS, FUNDS, HISTORY

TRACKING = {"588170": "950125", "588060": "000688", "515050": "931079"}
CSI_URL = ("https://www.csindex.com.cn/csindex-home/perf/index-perf?"
           "indexCode=000300&startDate=20250401&endDate=20251231")
# Values in CNY 100 million, transcribed from the archived issuer disclosures.
READINGS = {
    "AN202508011719566714": ("芯原二季末在手", 30.25, "在手余额", "芯原Q2"),
    "AN202509111741787515": ("芯原三季度新签进度", 12.05, "期内累计新签", "芯原Q3"),
    "AN202509291752879090": ("盛美在手", 90.715357, "在手余额", "盛美9月"),
    "AN202510081758293508": ("芯原三季度新签更新", 15.93, "季度新签预计", "芯原Q3"),
}
REVENUE_2024 = {"688521": 23.218856, "688082": 56.1774037566}


def cached(url, path):
    if not path.exists():
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        path.write_bytes(response.content)
    return path


def observations():
    archive = json.loads((OUT / "titles.json").read_text("utf8"))
    records = []
    for stock, titles in archive.items():
        for title in titles:
            aid = title["art_code"]
            if aid in READINGS:
                name, amount, kind, family = READINGS[aid]
                url = f"https://pdf.dfcfw.com/pdf/H2_{aid}_1.pdf"
                if not cached(url, OUT / f"{aid}.pdf").read_bytes().startswith(b"%PDF"):
                    raise ValueError(f"Invalid source for {aid}")
                records.append(dict(stock=stock, name=name, kind=kind, family=family, amount=amount,
                                    reported_at=pd.Timestamp(title["display_time"][:19]), source=url,
                                    prior_year_revenue=REVENUE_2024[stock],
                                    amount_to_revenue_pct=100 * amount / REVENUE_2024[stock]))
    if len(records) != len(READINGS):
        raise ValueError("Disclosure index does not match the reviewed set")
    return sorted(records, key=lambda e: e["reported_at"])


def aligned_prices(path, days):
    data = pd.read_csv(path, parse_dates=["date"]).set_index("date")
    return data.reindex(days)[["open", "close"]]


def five_days(frame, i):
    return 100 * (frame.close.iloc[i+5] / frame.open.iloc[i+1] - 1)


def matched_positions(features, anchor, decision, blocked):
    # Compare pre-publication prices with earlier decision closes. Every control
    # outcome finishes before publication, with disjoint holding windows.
    limits = pd.Series({"market_trend": 3., "market_vol": .5, "etf_trend": 5.})
    distances = (features - features.iloc[anchor]).abs().div(limits)
    valid = (distances.le(1).all(axis=1) & (features.index >= START))
    ranked = distances[valid].pow(2).sum(axis=1).sort_values(kind="stable")
    selected = []
    for date in ranked.index:
        j = features.index.get_loc(date)
        if j + 5 > anchor or j >= decision or not set(range(j, j+6)).isdisjoint(blocked):
            continue
        if all(abs(j - k) >= 5 for k in selected):
            selected.append(j)
        if len(selected) == 3:
            break
    return selected


def study():
    reports = json.loads((FUNDS / "fund_holdings.json").read_text("utf8"))
    market = pd.DataFrame(json.loads(cached(CSI_URL, OUT/"csi300.json").read_bytes())["data"])
    market.index = pd.to_datetime(market.tradeDate, format="%Y%m%d")
    market = market.sort_index()
    days = market.index
    assert days.is_unique and (market[["open", "close"]] > 0).all().all()
    closes = days + pd.Timedelta(hours=15)
    records = observations()
    public_times = [e["reported_at"] for e in records]
    public_times += [pd.Timestamp(e[3]).tz_convert("Asia/Shanghai").tz_localize(None) for e in EVENTS]
    blocked = set()
    for t in public_times:
        i = closes.searchsorted(t)
        # Exclude any control touching the initial publication or its outcome.
        blocked.update(range(days.searchsorted(t.normalize()), i+6))
    rows, controls = [], []
    for code in CODES:
        etf = aligned_prices(HISTORY/f"{code}_exchange.csv", days)
        sector = aligned_prices(HISTORY/f"{TRACKING[code]}_price_index.csv", days)
        assert etf.loc[START:].gt(0).all().all() and sector.loc[START:].gt(0).all().all()
        features = pd.DataFrame(dict(market_trend=100*market.close.pct_change(20),
                                     market_vol=100*market.close.pct_change().rolling(20).std(),
                                     etf_trend=100*etf.close.pct_change(20, fill_method=None)))
        for e in records:
            t = e["reported_at"]
            i = closes.searchsorted(t)
            prev = closes.searchsorted(t, side="left") - 1
            report = max((r for r in reports if r["etf"] == code and r["published_date"] < str(t.date())),
                         key=lambda r: r["period_end"])
            weight = sum(float(h["weight_pct"]) for h in report["holdings"] if h["stock"] == e["stock"])
            ret, broad, track = (five_days(s, i) for s in (etf, market, sector))
            excesses = []
            for j in matched_positions(features, prev, i, blocked):
                other = five_days(etf, j) - five_days(market, j)
                controls.append(dict(name=e["name"], etf=code, decision=days[j], entry=days[j+1],
                                     end=days[j+5], excess_pp=other, **features.iloc[j].to_dict()))
                excesses.append(other)
            rows.append(dict(**e, etf=code, decision=days[i], entry=days[i+1], end=days[i+5],
                             holding_pct=weight, top10_pct=sum(float(h["weight_pct"]) for h in report["holdings"]),
                             holding_source=report["report_url"], features_asof=days[prev],
                             **features.iloc[prev].to_dict(), etf_pct=ret, csi300_pct=broad,
                             tracking_pct=track, excess_pp=ret-broad, vs_tracking_pp=ret-track,
                             controls=len(excesses), matched_excess_pp=np.mean(excesses) if excesses else np.nan))
    return pd.DataFrame(rows), pd.DataFrame(controls)


def figure(rows):
    plt.rcParams.update({"font.family": "Microsoft YaHei", "axes.unicode_minus": False})
    fig, (a,b) = plt.subplots(1, 2, figsize=(12,4), layout="constrained", width_ratios=[1,1.5])
    weights = rows.pivot(index="name", columns="etf", values="holding_pct").loc[
        rows.name.drop_duplicates(), list(CODES)]
    a.imshow(weights, cmap="Blues", vmin=0, vmax=max(weights.max()), aspect="auto")
    for i in range(len(weights)):
        for j in range(len(CODES)):
            v=weights.iloc[i,j]
            a.text(j,i,f"{v:.2f}%" if v else "—",ha="center",va="center",color="white" if v>3 else "black")
    a.set(xticks=range(3),xticklabels=CODES,yticks=range(len(weights)),yticklabels=weights.index,
          title="公告公司占 ETF 净值的已披露权重")
    exposed=rows[rows.holding_pct>0].sort_values("reported_at")
    x=np.arange(len(exposed))
    for off,col,label,color in [(-.25,"etf_pct","持有该公司的 ETF","#156f69"),
                                (0,"csi300_pct","沪深300","#9a7443"),
                                (.25,"tracking_pct","ETF 跟踪指数","#8eabc3")]:
        b.bar(x+off,exposed[col],.25,label=label,color=color)
    b.axhline(0,color="#555",lw=.7)
    b.set(xticks=x,xticklabels=[f"{r.reported_at:%m/%d}\n{r.etf}" for r in exposed.itertuples()],
          ylabel="区间涨跌幅（%）",title="可执行开盘至第 5 个交易日收盘")
    b.legend(frameon=False,fontsize=8)
    fig.savefig(OUT/"market_comparison.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    results, matches = study()
    results.to_csv(OUT/"events_and_markets.csv", index=False, encoding="utf-8-sig")
    matches.to_csv(OUT/"controls.csv", index=False, encoding="utf-8-sig")
    figure(results)
