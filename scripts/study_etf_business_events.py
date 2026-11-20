"""Historical case studies of three independently selected demand indicators."""
import json
from dataclasses import dataclass

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from study_etf_order_events import TRACKING, aligned_prices, five_days
from study_etf_policy_events import FUNDS, HISTORY, OUT as POLICY, PROJECT
from study_etf_policy_matches import blocked_sessions, select_controls


@dataclass(frozen=True)
class Event:
    etf: str
    label: str
    public_day: str  # Shanghai calendar
    prior_close: str
    decision: str
    stocks: tuple[str, ...]
    source: str


EVENTS = (
    Event("515050", "海外云资本开支指引", "2025-10-30", "2025-10-29", "2025-10-30",
          ("300502", "300308"),
          "https://abc.xyz/investor/events/event-details/2025/2025-Q3-Earnings-Call-2025-4OI4Bac_Q9/"),
    Event("588060", "医疗影像 AI 政策", "2025-11-04", "2025-11-03", "2025-11-04",
          ("688271",), "https://www.nhc.gov.cn/guihuaxxs/c100133/202511/d1a42ae835c743b9b3e83ac0253c3e9f.shtml"),
    Event("588170", "晶圆厂实际资本开支", "2025-11-13", "2025-11-13", "2025-11-14",
          ("688012", "688120", "688072"),
          "https://www1.hkexnews.hk/listedco/listconews/sehk/2025/1113/2025111300783_c.pdf"),
)
OUT = PROJECT / "outputs/etf_business_events"


def run():
    data = json.loads((POLICY / "csi300_for_matching.json").read_bytes())["data"]
    market = pd.DataFrame(data).set_index(pd.to_datetime([r["tradeDate"] for r in data])).sort_index()
    days = market.index
    assert days.is_unique and market[["open", "close"]].gt(0).all().all()
    reports = json.loads((FUNDS / "fund_holdings.json").read_bytes())
    timeline = pd.read_csv(POLICY / "timeline.csv")
    previous = pd.read_csv(POLICY / "descriptive_returns.csv").query("sessions == 5")
    blocked = blocked_sessions(days, previous.merge(timeline, on="event", validate="many_to_one"))
    for e in EVENTS:
        blocked[days.get_loc(e.public_day):days.get_loc(e.decision) + 6] = True
    # Additional procurement disclosures reviewed for the medical case.
    for date in ("2025-09-30", "2025-10-20", "2025-11-14", "2025-11-25"):
        i = days.get_loc(date)
        blocked[i:i + 7] = True

    rows, controls = [], []
    for e in EVENTS:
        code = e.etf
        fund = aligned_prices(HISTORY / f"{code}_exchange.csv", days)
        path = HISTORY / f"{TRACKING[code]}_price_index.csv"
        sector = aligned_prices(path, days)
        public = pd.Timestamp(pd.read_csv(path, usecols=["publication_date"]).publication_date.dropna().iloc[0])
        features = pd.DataFrame({
            "market": 100 * market.close.pct_change(20),
            "vol": 100 * market.close.pct_change().rolling(20).std(),
            code: 100 * sector.close.where(days >= public).pct_change(20, fill_method=None),
        })
        available = (fund.gt(0).all(axis=1) & sector.gt(0).all(axis=1)).to_numpy()
        pre, i = days.get_loc(e.prior_close), days.get_loc(e.decision)
        assert i - pre == 1 and available[pre:i + 6].all() and features.iloc[pre].notna().all()
        report = max((r for r in reports if r["etf"] == code and r["published_date"] < e.public_day),
                     key=lambda r: r["period_end"])
        linked = {h["stock"]: float(h["weight_pct"]) for h in report["holdings"] if h["stock"] in e.stocks}
        assert set(linked) == set(e.stocks)
        eligible, pairs = select_controls(features, pre, i - pre, blocked, available)
        excesses = []
        for distance, j in pairs:
            k = j + i - pre
            excess = five_days(fund, k) - five_days(market, k)
            excesses.append(excess)
            controls.append(dict(etf=code, feature_day=days[j], entry=days[k + 1], end=days[k + 5],
                                 distance=distance, excess_pp=excess))
        ret, broad, theme = (five_days(frame, i) for frame in (fund, market, sector))
        rows.append(dict(etf=code, event=e.label, public_day=e.public_day, source=e.source,
                         prior_close=e.prior_close, decision=e.decision, entry=days[i+1], end=days[i+5],
                         holdings_asof=report["period_end"], holdings_published=report["published_date"],
                         holdings_source=report["report_url"], linked_stocks=",".join(e.stocks),
                         disclosed_weight_pct=sum(linked.values()), etf_pct=ret, broad_pct=broad,
                         tracking_pct=theme, excess_pp=ret-broad, eligible=eligible, matches=len(pairs),
                         control_mean_pp=np.mean(excesses) if excesses else np.nan))
    return pd.DataFrame(rows), pd.DataFrame(controls, columns=["etf","feature_day","entry","end","distance","excess_pp"])


def figure(rows):
    plt.rcParams.update({"font.family": "Microsoft YaHei", "axes.unicode_minus": False})
    ax = rows.set_index("etf")[["etf_pct", "broad_pct", "tracking_pct"]].rename(columns={
        "etf_pct": "ETF", "broad_pct": "沪深300", "tracking_pct": "各自跟踪指数"
    }).plot.bar(color=["#23635c", "#a37844", "#85a4c1"], rot=0, figsize=(8, 4))
    ax.set_xticks(range(len(rows)), [f"{r.etf} · {r.event}\n{r.entry:%m/%d}—{r.end:%m/%d}"
                                    for r in rows.itertuples()])
    ax.set(title="三条业务线索公布后，各自五个交易日的价格表现", xlabel="", ylabel="涨跌幅（%）")
    ax.axhline(0, color="#555", linewidth=.8)
    ax.legend(frameon=False)
    ax.figure.tight_layout()
    ax.figure.savefig(OUT / "windows.png", dpi=160)
    plt.close(ax.figure)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    rows, controls = run()
    rows.to_csv(OUT / "windows.csv", index=False, encoding="utf-8-sig")
    controls.to_csv(OUT / "controls.csv", index=False, encoding="utf-8-sig")
    figure(rows)
