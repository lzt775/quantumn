"""Compare policy windows with historically similar, already observed market regimes."""
import json

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from study_etf_order_events import TRACKING, aligned_prices, cached, five_days
from study_etf_policy_events import CODES, HISTORY, OUT, PROJECT

MARKET_URL = ("https://www.csindex.com.cn/csindex-home/perf/index-perf?"
              "indexCode=000300&startDate=20240701&endDate=20251128")
TOLERANCE = {"market": 3., "vol": .5, **dict.fromkeys(CODES, 5.)}


def blocked_sessions(days, reference):
    intervals = [(r.shanghai[:10], r.end) for r in reference.itertuples()]
    orders = pd.read_csv(PROJECT/"outputs/etf_order_events/events_and_markets.csv")
    buyers = pd.read_csv(PROJECT/"outputs/etf_buyer_events/windows.csv")
    intervals.extend((r.reported_at[:10], r.end) for r in orders.itertuples())
    intervals.extend((r.notice, r.end) for r in buyers.itertuples())
    blocked = np.zeros(len(days), dtype=bool)
    for start, end in intervals:
        blocked[days.searchsorted(pd.Timestamp(start)):days.searchsorted(pd.Timestamp(end), side="right")] = True
    return blocked


def select_controls(features, pre, lag, blocked, available):
    # pre is the last close strictly before publication. Reproduce the same
    # gap to the decision close for each control. Outcomes never enter ranking.
    diff = (features - features.iloc[pre]).abs().div(pd.Series(TOLERANCE)[features.columns])
    eligible = []
    for j in range(max(0, pre-252), pre-lag-5+1):
        end = j+lag+5
        if (available[j:end+1].all() and not blocked[j:end+1].any()
                and diff.iloc[j].le(1).all()):
            eligible.append((float(diff.iloc[j].pow(2).mean()), j))
    selected = []
    for distance, j in sorted(eligible):
        if all(abs(j-k) >= 5 for _, k in selected):
            selected.append((distance, j))
            if len(selected) == 3:
                break
    return len(eligible), selected


def run():
    raw = json.loads(cached(MARKET_URL, OUT/"csi300_for_matching.json").read_bytes())["data"]
    market = pd.DataFrame(raw).set_index(pd.to_datetime([x["tradeDate"] for x in raw])).sort_index()
    days = market.index
    assert days.is_unique and market[["open","close"]].gt(0).all().all()
    etfs = {c: aligned_prices(HISTORY/f"{c}_exchange.csv", days) for c in CODES}
    sectors = {c: aligned_prices(HISTORY/f"{TRACKING[c]}_price_index.csv", days) for c in CODES}
    features = pd.DataFrame({"market": 100*market.close.pct_change(20),
                             "vol": 100*market.close.pct_change().rolling(20).std()})
    for c, index in sectors.items():
        metadata = pd.read_csv(HISTORY/f"{TRACKING[c]}_price_index.csv", usecols=["publication_date"])
        public = pd.Timestamp(metadata.publication_date.dropna().iloc[0])
        features[c] = 100*index.close.where(days >= public).pct_change(20, fill_method=None)

    timeline = pd.read_csv(OUT/"timeline.csv")
    reference = pd.read_csv(OUT/"descriptive_returns.csv", dtype={"etf":str}).query("sessions == 5")
    joined = reference.merge(timeline, on="event", validate="many_to_one")
    blocked = blocked_sessions(days, joined)
    closes = days + pd.Timedelta(hours=15)
    rows, controls = [], []
    for e in timeline.itertuples():
        t = pd.Timestamp(e.shanghai).tz_localize(None)
        pre = closes.searchsorted(t)-1
        decision = days.get_loc(pd.Timestamp(e.decision))
        lag = decision-pre
        assert lag == 1 and days[decision+1] == pd.Timestamp(e.execution)
        for group in [(c,) for c in CODES]+[CODES]:
            mode = "common" if len(group)>1 else "individual"
            cols = ["market","vol",*group]
            available = np.logical_and.reduce([etfs[c].gt(0).all(axis=1).to_numpy() for c in group])
            n, selected = select_controls(features[cols], pre, lag, blocked, available)
            for c in group:
                def measures(i):
                    fund, broad, theme = [five_days(f,i) for f in (etfs[c],market,sectors[c])]
                    return dict(fund_pct=fund, broad_pct=broad, theme_pct=theme,
                                fund_vs_market_pp=fund-broad, fund_vs_theme_pp=fund-theme)
                event = measures(decision)
                original = reference.loc[(reference.event==e.event)&(reference.etf==c)].iloc[0]
                assert days[decision+5]==pd.Timestamp(original.end)
                np.testing.assert_allclose(event["fund_pct"], original.return_pct, atol=1e-8)
                key = dict(family=e.family, stage=e.stage, event=e.event, etf=c, mode=mode)
                peers = []
                for distance,j in selected:
                    stats = measures(j+lag)
                    controls.append(dict(**key, feature_day=days[j], decision=days[j+lag],
                                         entry=days[j+lag+1], end=days[j+lag+5], distance=distance,
                                         market_trend=features.market.iloc[j], vol=features.vol.iloc[j],
                                         theme_trend=features[c].iloc[j], **stats))
                    peers.append(stats["fund_vs_market_pp"])
                mean = np.mean(peers) if peers else np.nan
                rows.append(dict(**key, feature_day=days[pre], decision=days[decision], entry=days[decision+1],
                                 market_trend=features.market.iloc[pre], vol=features.vol.iloc[pre],
                                 theme_trend=features[c].iloc[pre], eligible=n, matches=len(peers), **event,
                                 control_mean_pp=mean, gap_pp=event["fund_vs_market_pp"]-mean,
                                 control_min_pp=min(peers,default=np.nan), control_max_pp=max(peers,default=np.nan)))
    return pd.DataFrame(rows), pd.DataFrame(controls)


def figure(results):
    plt.rcParams.update({"font.family":"Microsoft YaHei", "axes.unicode_minus":False})
    labels = ["美方撤销授权","中方公布管制","磋商共识","公布暂停安排","正式暂停"]
    fig, axes = plt.subplots(1,2,figsize=(10.8,4),layout="constrained",sharey=True)
    for ax, mode, title in zip(axes, ["individual","common"], ["各基金分别配对","三只基金使用相同历史日期"]):
        data = results[results["mode"]==mode].pivot(index="entry",columns="etf",values="gap_pp")[list(CODES)]
        count = results[results["mode"]==mode].pivot(index="entry",columns="etf",values="matches")[list(CODES)]
        cmap = plt.get_cmap("RdBu").copy()
        cmap.set_bad("#e9edf0")
        limit = max(1,results.gap_pp.abs().max())
        ax.imshow(data,aspect="auto",cmap=cmap,vmin=-limit,vmax=limit)
        for i,row in enumerate(data.to_numpy()):
            for j,v in enumerate(row):
                label = f"{v:+.1f}\n({count.iloc[i,j]})" if np.isfinite(v) else "无对照"
                ax.text(j,i,label,ha="center",va="center",color="white" if abs(v)>limit*.55 else "#263746")
        ax.set(xticks=range(3),xticklabels=CODES,yticks=range(5),yticklabels=labels,title=title)
    fig.suptitle("事件窗口比相似历史窗口多跑赢沪深 300 多少？\n百分点，括号为对照窗口数")
    fig.savefig(OUT/"matched_policy_windows.png",dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    result, controls = run()
    result.to_csv(OUT/"matched_policy_summary.csv",index=False,encoding="utf-8-sig")
    controls.to_csv(OUT/"matched_policy_controls.csv",index=False,encoding="utf-8-sig")
    figure(result)
