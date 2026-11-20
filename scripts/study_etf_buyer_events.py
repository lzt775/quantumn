"""Replay verified China Mobile procurement milestones against 515050 and its markets."""
import json
from urllib.parse import quote

import matplotlib.pyplot as plt
import pandas as pd

from quantumn.data.binary_quotes import read_binary_slice
from study_etf_order_events import CSI_URL, aligned_prices, cached, five_days, matched_positions
from study_etf_order_events import OUT as ORDER_DIR
from study_etf_policy_events import EVENTS, HISTORY, PROJECT

OUT = PROJECT / "outputs/etf_buyer_events"
MIRROR = "https://hhxdata-obs.obs.cn-southwest-2.myhuaweicloud.com/a_cachepdf/" + quote("中国移动采购与招标网/")
# Fund report published August 30, dated June 30. Table 7.3.1, PDF pp. 40–41.
HOLDINGS = {"000063": ("中兴通讯", 6.17), "000938": ("紫光股份", 2.83),
            "002396": ("星网锐捷", 0.62), "600487": ("亨通光电", 1.78)}
NOTICES = [
    ("甘肃光模块", "询比", "2025-09-15", "20250915170105883", ()),
    ("上海 WiFi 6", "中选结果", "2025-09-15", "20250915223729932", ("000063",)),
    ("高端路由交换", "中标结果（包2/4/6）", "2025-09-17", "20250917185117422",
     ("000063", "000938", "002396")),
    ("甘肃光模块", "候选公示", "2025-09-28", "20250928175101215", ("600487",)),
]


def stock_quotes(code, days):
    data_dir = PROJECT / "qlib_data/cn_data_2026-11-16"
    calendar = pd.DatetimeIndex(pd.read_csv(data_dir/"calendars/day.txt", header=None)[0])
    start, end = int(calendar.get_loc(days[0])), int(calendar.get_loc(days[-1])) + 1
    symbol = ("sh" if code.startswith("6") else "sz") + code
    frame = pd.DataFrame({field: read_binary_slice(data_dir, symbol, field, start, end)
                          for field in ("open", "close")}, index=calendar[start:end])
    if not frame.index.equals(days):
        raise ValueError(f"Qlib and CSI calendars differ for {code}")
    return frame


def study():
    market = pd.DataFrame(json.loads(cached(CSI_URL, ORDER_DIR/"csi300.json").read_bytes())["data"])
    market.index = pd.to_datetime(market.tradeDate, format="%Y%m%d")
    market = market.sort_index()
    days = market.index
    etf = aligned_prices(HISTORY/"515050_exchange.csv", days)
    sector = aligned_prices(HISTORY/"931079_price_index.csv", days)
    stocks = {c: stock_quotes(c, days) for c in HOLDINGS}
    closes = days + pd.Timedelta(hours=15)
    features = pd.DataFrame(dict(market_trend=100*market.close.pct_change(20),
                                 market_vol=100*market.close.pct_change().rolling(20).std(),
                                 etf_trend=100*etf.close.pct_change(20)))
    sector_trend = 100*sector.close.pct_change(20)
    # No verified intraday publication timestamp. Use the next trading close for
    # the decision, and only prices strictly before the notice date for matching.
    blocked_dates = [pd.Timestamp(n[2]) + pd.Timedelta(hours=23, minutes=59) for n in NOTICES]
    blocked_dates += [pd.Timestamp(e[3]).tz_convert("Asia/Shanghai").tz_localize(None) for e in EVENTS]
    old_events = pd.read_csv(ORDER_DIR/"events_and_markets.csv")
    blocked_dates += list(pd.to_datetime(old_events.reported_at.unique()))
    blocked = set()
    for t in blocked_dates:
        blocked.update(range(days.searchsorted(t.normalize()), closes.searchsorted(t)+6))

    results, links, controls = [], [], []
    for name, stage, date, pdf, codes in NOTICES:
        i = days.searchsorted(pd.Timestamp(date), side="right")
        prev = days.searchsorted(pd.Timestamp(date)) - 1
        prices = [etf, sector, market] + [stocks[c] for c in codes]
        for frame in prices:
            if not frame.iloc[i+1:i+6][["open","close"]].gt(0).all().all():
                raise ValueError(f"Missing prices for {name}, {date}")
        ret, track, broad = [five_days(frame, i) for frame in prices[:3]]
        # In addition to the earlier ETF/market calipers, require a similar
        # 20-day theme-index return (within 5 points). Never use future outcomes.
        valid_features = features.where((sector_trend-sector_trend.iloc[prev]).abs() <= 5, axis=0)
        matched = matched_positions(valid_features, prev, i, blocked)
        for j in matched:
            controls.append(dict(project=name, stage=stage, decision=days[j], entry=days[j+1], end=days[j+5],
                                 etf_pct=five_days(etf,j), sector_pct=five_days(sector,j),
                                 csi300_pct=five_days(market,j)))
        for c in codes:
            links.append(dict(project=name, date=date, stock=c, issuer=HOLDINGS[c][0],
                              weight_pct=HOLDINGS[c][1], return_pct=five_days(stocks[c],i),
                              holding_date="2025-06-30", holding_published="2025-08-30",
                              proposed_share_pct=60 if c=="600487" else None,
                              framework_cap_cny=938100 if c=="600487" else None,
                              prior_revenue_cny=59984212421.78 if c=="600487" else None))
        results.append(dict(project=name, stage=stage, notice=date, entry=days[i+1], end=days[i+5],
                            decision=days[i], market_asof=days[prev], matches=len(matched),
                            linked_weight_pct=sum(HOLDINGS[c][1] for c in codes) if codes else None,
                            etf_pct=ret, sector_pct=track, csi300_pct=broad, vs_sector_pp=ret-track,
                            vs_csi300_pp=ret-broad, pdf=MIRROR+pdf+".pdf"))
    return pd.DataFrame(results), pd.DataFrame(links), pd.DataFrame(controls, columns=[
        "project", "stage", "decision", "entry", "end", "etf_pct", "sector_pct", "csi300_pct"])


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    rows, links, controls = study()
    for filename, frame in [("windows", rows), ("linked_stocks", links), ("controls", controls)]:
        frame.to_csv(OUT/f"{filename}.csv", index=False, encoding="utf-8-sig")
    plt.rcParams.update({"font.family": "Microsoft YaHei", "axes.unicode_minus": False})
    chart = rows.drop_duplicates("entry").set_index("entry")[["etf_pct","sector_pct","csi300_pct"]].copy()
    chart.columns = ["515050", "5G 通信主题指数", "沪深 300"]
    chart.index = [f"{r.entry:%m/%d}–{r.end:%m/%d}" for r in rows.drop_duplicates("entry").itertuples()]
    ax = chart.plot.bar(figsize=(8.2,3.8), rot=0, color=["#15766f","#8aa9ba","#bd8948"])
    ax.axhline(0,color="#555",lw=.8)
    ax.set(xlabel="可执行开盘至第 5 个交易日收盘（2025 年）", ylabel="涨跌幅（%）",
           title="运营商采购公示后的三个行情窗口")
    ax.legend(frameon=False, ncol=3)
    ax.figure.tight_layout()
    ax.figure.savefig(OUT/"windows.png",dpi=150)
    plt.close(ax.figure)
