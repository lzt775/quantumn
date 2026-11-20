"""Audit CPI surprises and the two-year Treasury repricing before China's next open."""
from decimal import Decimal, ROUND_HALF_UP

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from quantumn.data.etf_research_market import market_history
from study_etf_fomc import OUT, event_window, market_prices
from study_etf_macro_history import CPI
from study_etf_order_events import cached
from study_etf_policy_events import CODES, HISTORY

PREVIEWS = [
    ("2025-10-24", "2025-10-23", ".41", ".3", "USCPI_Prev_Oct2025_update_24969dda49"),
    ("2026-01-13", "2026-01-12", ".37", ".3", "USCPI_Prev_Jan20261_93e1324d4f"),
    ("2026-02-13", "2026-02-11", ".29", ".2", "USCPI_Prev_Feb2026_4401ef516e"),
    ("2026-03-11", "2026-03-09", ".25", ".3", "USCPI_Prev_Mar2026_1_27e0518dca"),
    ("2026-04-10", "2026-04-08", ".93", ".9", "USCPI_Prev_Apr2026_76aa0947d0"),
    ("2026-05-12", "2026-05-11", ".56", ".6", "USCPI_Prev_May2026_ce44dfba74"),
    ("2026-06-10", "2026-06-08", ".51", ".5", "USCPI_Prev_Jun2026_60d51aa23f"),
    ("2026-07-14", "2026-07-13", "-.20", "-.4", "USCPI_Prev_Jul2026_eac4f46f6a"),
    ("2026-08-12", "2026-08-10", ".12", ".1", "USCPI_Prev_Aug2026_902b37e77b"),
    ("2026-09-11", "2026-09-09", ".39", ".4", "USCPI_Prev_Sep2026_e24a7ca34e"),
    ("2026-10-14", "2026-10-12", ".58", ".6", "USCPI_Prev_Oct2026_992b66869b"),
    ("2026-11-10", "2026-11-09", ".23", ".4", "USCPI_Nov2026_Preview_b7701f6c14"),
]
YIELDS = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS2&cosd=2025-04-01&coed=2026-11-17"
INDEX = ("https://www.csindex.com.cn/csindex-home/perf/index-perf?"
         "indexCode=000300&startDate=20250401&endDate=20261119")
SPLITS = {"515050": "2026-05-13", "588170": "2026-07-06"}
CONTEXT = {
    "2025-04-10": ("4月11日公布对美加征关税调整", "https://m.mof.gov.cn/czxw/202504/t20250411_3961824.htm"),
    "2025-05-13": ("公布前中美关税调整", CPI[1][-1]),
    "2025-10-24": ("休市期间吉隆坡磋商", "https://www.mofcom.gov.cn/xwfb/ldrhd/art/2025/art_22020750a87b4da79db41ce5801dd03f.html"),
    "2026-02-13": ("春节长假", "https://www.sse.com.cn/disclosure/announcement/general/c/c_20260205_10808618.shtml"),
}


def fund_prices(code, days):
    fund = pd.read_csv(HISTORY / f"{code}_exchange.csv", parse_dates=["date"]).set_index("date")
    path = OUT / f"{code}_nov_tail.csv"
    if not path.exists():
        tail = market_history("sh"+code, "2026-11-16", "2026-11-19", "tencent")
        pd.DataFrame(tail).to_csv(path, index=False)
    tail = pd.read_csv(path, parse_dates=["date"]).set_index("date")
    overlap = tail.index.intersection(fund.index)
    assert len(overlap) >= 1
    np.testing.assert_allclose(tail.loc[overlap, ["open","close"]], fund.loc[overlap, ["open","close"]])
    fund = pd.concat([fund, tail.loc[tail.index > fund.index.max()]]).reindex(days)
    raw_change = 100*fund.close.pct_change(fill_method=None)
    fund["return_pct"] = fund.return_pct.fillna(raw_change)
    if code in SPLITS:
        date = pd.Timestamp(SPLITS[code])
        assert raw_change.at[date] < -50
        fund.loc[date:, ["open","close"]] *= 3
        fund.loc[date, "return_pct"] = 100*fund.close.pct_change(fill_method=None).at[date]
    return fund


def classify(surprise, bp):
    if surprise == 0:
        return "符合预期"
    if abs(bp) < 5:
        return "债息变动不足5bp"
    return "同向" if surprise * bp > 0 else "反向"


def study():
    OUT.mkdir(exist_ok=True, parents=True)
    market = market_prices(cached(INDEX, OUT / "csi300_through_nov19.json"))
    funds = {c: fund_prices(c, market.index) for c in CODES}
    yields = pd.read_csv(cached(YIELDS, OUT/"dgs2.csv"), parse_dates=["observation_date"]
                         ).set_index("observation_date").DGS2.dropna().sort_index()
    events = CPI + [(d,p,e,a,f"https://media.marketnews.com/{pdf}.pdf") for d,p,e,a,pdf in PREVIEWS]
    fomc = pd.to_datetime(pd.read_excel(cached(
        "https://www.frbsf.org/wp-content/uploads/USMPD.xlsx", OUT/"USMPD.xlsx"
    ), sheet_name="Statements", usecols=["date_time"]).date_time).dt.tz_localize("America/New_York").dt.tz_convert("Asia/Shanghai")
    records = []
    for date, preview, estimate, actual, source in events:
        assert preview < date and pd.Timestamp(date) in yields.index
        j = yields.index.get_loc(pd.Timestamp(date))
        bp = round(100*(yields.iloc[j] - yields.iloc[j-1]))
        expected = Decimal(estimate).quantize(Decimal(".1"), rounding=ROUND_HALF_UP)
        surprise = float(Decimal(actual)-expected)
        release = pd.Timestamp(date+" 08:30", tz="America/New_York").tz_convert("Asia/Shanghai")
        quote = pd.Timestamp(date+" 15:30", tz="America/New_York").tz_convert("Asia/Shanghai")
        for code, fund in funds.items():
            stats = event_window(release, fund, market)
            first = stats["decision"]
            assert quote.tz_localize(None) < first + pd.Timedelta(hours=9, minutes=30)
            end_close = (stats["end"] + pd.Timedelta(hours=15)).tz_localize("Asia/Shanghai")
            overlaps = fomc.loc[(fomc > release) & (fomc <= end_close)]
            note, context_source = CONTEXT.get(date, ("",""))
            records.append(dict(etf=code, us_date=date, month=str(pd.Period(date,"M")-1),
                                preview_date=preview, forecast_source=source, estimate_pct=estimate,
                                expected_pct=float(expected), actual_pct=float(actual), surprise_pp=surprise,
                                actual_source=f"https://www.bls.gov/news.release/archives/cpi_{release:%m%d%Y}.htm",
                                prior_us_quote=yields.index[j-1], previous_yield_pct=yields.iloc[j-1],
                                yield_pct=yields.iloc[j], yield_delta_bp=bp, quote_time_cn=quote.isoformat(),
                                group=classify(surprise,bp), calendar_delay=(first-pd.Timestamp(date)).days,
                                known_context=note, context_source=context_source,
                                subsequent_fomc_cn=",".join(overlaps.dt.strftime("%Y-%m-%d %H:%M")),
                                first_intraday_pct=100*(fund.close.at[first]/fund.open.at[first]-1), **stats))
    return pd.DataFrame(records)


def figure(rows):
    plt.rcParams.update({"font.family":"Microsoft YaHei","axes.unicode_minus":False})
    events = rows.drop_duplicates("us_date").set_index("us_date")
    data = rows.pivot(index="us_date",columns="etf",values="excess_pp")[list(CODES)]
    fig,(a,b)=plt.subplots(2,1,figsize=(12,6.6),sharex=True,layout="constrained")
    x=np.arange(len(events))
    a.bar(x,events.yield_delta_bp,color=["#b55545" if v=="同向" else "#788b97" for v in events.group])
    for v in (-5,5):
        a.axhline(v,color="#777",linewidth=.8,linestyle="--")
    a.set(title="CPI 公布日的两年期美债收益率变化 · 红色为达到 5 基点且与 CPI 意外同向",ylabel="基点")
    for i,c in enumerate(CODES):
        b.bar(x+(i-1)*.23,data[c],width=.23,label=c)
    b.axhline(0,color="#555",lw=.7)
    b.set(title="各 ETF 次日执行后五个交易日相对沪深 300 的收益",ylabel="百分点")
    b.set_xticks(x,[s[2:] for s in events.index],rotation=45,ha="right")
    b.legend(ncol=3,frameon=False)
    fig.savefig(OUT/"cpi_yields.png",dpi=160)
    plt.close(fig)


if __name__ == "__main__":
    rows = study()
    rows.to_csv(OUT/"cpi_yields.csv",index=False,encoding="utf-8-sig")
    pd.DataFrame([
        ("2025-10", "", "停摆，未发布当月总体指数", "https://www.bls.gov/cpi/additional-resources/2025-federal-government-shutdown-impact-cpi.htm"),
        ("2025-11", "2025-12-18", "发布值为两个月累计变化，缺可比单月环比", "https://www.bls.gov/news.release/archives/cpi_12182025.htm"),
    ], columns=["month","us_date","reason","source"]).to_csv(OUT/"cpi_missing.csv",index=False,encoding="utf-8-sig")
    figure(rows)
