"""Reconstruct dated disclosures, holding links and descriptive ETF reactions."""
import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

PROJECT = Path(__file__).resolve().parents[1]
ARCHIVE = PROJECT / "outputs/01a0d206-1797-72e3-a158-b2dea8197a7e"
FUNDS = ARCHIVE / "etf_three_way_20261117"
HISTORY = ARCHIVE / "etf_core_cash_20261118/history"
OUT = PROJECT / "outputs/etf_policy_events"
CODES = ("588170", "588060", "515050")
EVENTS = [
    ("US-VEU", "撤销三家在华晶圆厂通用授权", "文件公开", "2025-08-29T08:45:00-04:00",
     "2025-12-31", "us_filing.pdf", "https://public-inspection.federalregister.gov/2025-16735.pdf"),
    ("CN-61", "境外稀土物项及先进制程用途", "公布", "2025-10-09T09:00:00+08:00",
     "一（三）当日；一（一）、一（二）原定12月1日", "cn61.html",
     "https://www.mofcom.gov.cn/zwgk/zcfb/art/2025/art_7fc9bff0fb4546ecb02f66ee77d0e5f6.html"),
    ("CN-61", "吉隆坡经贸磋商形成基本共识", "磋商背景", "2025-10-26T17:36:00+08:00",
     "尚待确认细节", "talks.html", "https://www.mofcom.gov.cn/xwfb/ldrhd/art/2025/art_22020750a87b4da79db41ce5801dd03f.html"),
    ("CN-61", "明确将暂停十月相关措施一年", "公开安排", "2025-10-30T14:58:00+08:00",
     "具体方案待落实", "deal.html", "https://www.mofcom.gov.cn/xwfb/xwfyrth/art/2025/art_c42035acf50846ffb9fb4761ee224faf.html"),
    ("CN-61", "第70号公告正式暂停第61号等措施", "正式落地", "2025-11-07T18:00:00+08:00",
     "自当日起至2026-11-10（原文）", "cn70.html", "https://www.mofcom.gov.cn/zcfb/blgg/gg/2025/art/2025/art_da147202d0934ddebe252772e95ed7b3.html"),
]
MAIN = "已核实产业关联"
DOWN = "下游产品旁证"
UNKNOWN = "未建立具体关联"
ACM = "https://star.sse.com.cn/disclosure/listedinfo/announcement/c/new/2025-07-24/688082_20250724_D1LW.pdf"
MONTAGE = "https://static.cninfo.com.cn/finalpage/2025-04-11/1223058389.PDF"
SMIC = "https://www.smics.com/uploads/e_00981ar-20200418.pdf"


def company_links():
    # "Known by" is a conservative upper bound on the public date for older documents.
    links = {("US-VEU", "688082"): (MAIN, "设备供应商，已披露集团客户SK海力士", "2025-07-24", ACM, "PDF 12、30"),
             ("US-VEU", "688008"): (MAIN, "接口芯片，三星电子及海力士集团客户", "2025-04-11", MONTAGE, "内存模组行业情况"),
             ("CN-61", "688981"): (MAIN, "晶圆代工，已披露14纳米量产", "2020-12-31", SMIC, "年报印刷页12")}
    # Evidence of firm-level activity; no weight is attributed to the physical
    # plant, controlled shipment or revenue from a particular customer.
    reports = json.loads((FUNDS / "company_facts.json").read_text("utf8"))["reports"]
    rules = [("688012", MAIN, "设备供应，5纳米及以下逻辑产线刻蚀", 33),
             ("688256", MAIN, "芯片研发，7纳米物理设计应用于思元产品", 14),
             ("688521", MAIN, "芯片设计，先进工艺成功流片", 13),
             ("300308", DOWN, "光模块产品集成先进DSP，属于下游应用", 23),
             ("300502", DOWN, "光通信模块产品，具体受管制交易未知", 9),
             ("002463", DOWN, "印制电路板制造，具体受管制交易未知", 9),
             ("002384", DOWN, "电子电路及组件供应，具体受管制交易未知", 10)]
    for code, tier, role, page in rules:
        report = next(r for r in reports if r["code"] == code and r["period_end"] == "2025-06-30")
        links["CN-61", code] = tier, role, report["published_date"], report["report_url"], f"PDF {page}"
    return links


def study():
    holdings = json.loads((FUNDS / "fund_holdings.json").read_text("utf8"))
    quotes = {c: pd.read_csv(HISTORY / f"{c}_exchange.csv", index_col="date") for c in CODES}
    # Funds have different inception dates. Use the exchange calendar for the event window.
    calendar = PROJECT / "qlib_data/cn_data_2026-11-16/calendars/day.txt"
    days = pd.Index([d for d in calendar.read_text().split() if "2025-08-01" <= d <= "2025-12-31"])
    quotes = {c: q.loc[days] for c, q in quotes.items()}
    assert days.is_unique and days.is_monotonic_increasing and all(q.index.equals(days) for q in quotes.values())
    closes = pd.DatetimeIndex(days).tz_localize("Asia/Shanghai") + pd.Timedelta(hours=15)
    links = company_links()
    timeline, components, returns = [], [], []
    for family, title, kind, published, effective, source_file, url in EVENTS:
        assert (OUT / "sources" / source_file).stat().st_size > 1000
        timestamp = pd.Timestamp(published).tz_convert("Asia/Shanghai")
        day = timestamp.strftime("%Y-%m-%d")
        i = closes.searchsorted(timestamp)
        timeline.append(dict(family=family, event=title, stage=kind, published=published, shanghai=str(timestamp),
                             decision=days[i], execution=days[i+1], effective=effective, source=url))
        for code in CODES:
            fund = max((f for f in holdings if f["etf"] == code and f["published_date"] < day),
                       key=lambda f: f["period_end"])
            assert len({h["stock"] for h in fund["holdings"]}) == 10
            for h in fund["holdings"]:
                link = links.get((family, h["stock"]))
                tier, role, known_by, issuer, locator = (link if link and link[2] < day else
                    (UNKNOWN, "未获足以支持本轮口径的正面证据", "", "", ""))
                components.append(dict(event=title, family=family, date=day, etf=code, stock=h["stock"], name=h["name"],
                                       weight=float(h["weight_pct"]), tier=tier, role=role, known_by=known_by,
                                       source=issuer, location=locator, fund_period=fund["period_end"],
                                       fund_published=fund["published_date"], fund_url=fund["report_url"]))
            q = quotes[code]
            # All observed windows end in 2025, before the two 2026 unit splits.
            for n in (1, 5, 20):
                entry, end = days[i+1], days[i+n]
                assert end < "2026-01-01"
                returns.append(dict(event=title, etf=code, entry=entry, end=end, sessions=n,
                                    return_pct=100*(q.at[end, "close"]/q.at[entry, "open"]-1)))
    t, c, r = map(pd.DataFrame, (timeline, components, returns))
    w = c.pivot_table(index=["date", "family", "event", "etf"], columns="tier",
                      values="weight", aggfunc="sum", fill_value=0).reset_index()
    w["disclosed_pct"] = w[[MAIN, DOWN, UNKNOWN]].sum(axis=1)
    w["outside_top10_pct"] = 100 - w.disclosed_pct
    assert w.disclosed_pct.between(0,100).all()
    return t, c, r, w


def figures(t, weights):
    plt.rcParams.update({"font.family": "Microsoft YaHei", "axes.unicode_minus": False})
    fig, ax = plt.subplots(figsize=(10, 3.4), layout="constrained")
    dates = pd.to_datetime(t.shanghai, utc=True).dt.tz_convert("Asia/Shanghai").dt.tz_localize(None)
    labels = ["三家在华晶圆厂\n美方撤销授权", "第61号公告\n分项实施", "磋商\n基本共识", "暂停安排\n公开", "第70号公告\n正式暂停"]
    for date, height, label in zip(dates, [.7, .7, -.67, .76, -.35], labels):
        ax.plot([date,date],[0,height],color="#557788")
        ax.scatter(date,0,color="#176f66")
        ax.text(date,height, date.strftime("%m/%d")+"\n"+label, ha="center",
                va="bottom" if height>0 else "top", fontsize=10)
    ax.axhline(0,color="#415663",lw=.8)
    ax.set_ylim(-1.45,1.65);ax.margins(x=.08);ax.axis("off")
    ax.set_title("两条政策线的五个公开节点 · 2025 年（北京时间）")
    fig.savefig(OUT/"timeline.png",dpi=150)
    fig,axes=plt.subplots(1,2,figsize=(10,3.7),sharex=True,layout="constrained")
    for ax, day, title in zip(axes,["2025-08-29","2025-10-09"],["美国晶圆厂授权 · 客户集团关联","中国稀土许可 · 先进制程业务关联"]):
        data=weights[weights.date==day].set_index("etf").loc[list(CODES)]
        left=np.zeros(len(data))
        for col,color,label in [(MAIN,"#217b70","已核实产业关联"),(DOWN,"#d89a4c","下游产品旁证"),
                                (UNKNOWN,"#ced9dd","前十中待核"),("outside_top10_pct","#f0f0ee","前十之外及其他资产")]:
            ax.barh(data.index,data[col],left=left,color=color,label=label)
            left+=data[col].to_numpy()
        for i,v in enumerate(data[MAIN]):
            ax.text(max(v,1)+.8,i,f"{v:.2f}%",va="center",fontsize=9)
        ax.set(title=title,xlim=(0,100),xlabel="占基金净值（%）")
        ax.spines[["top","right"]].set_visible(False)
    fig.legend(*axes[0].get_legend_handles_labels(),loc="outside lower center",ncol=4,frameon=False)
    fig.savefig(OUT/"exposure.png",dpi=150)
    plt.close("all")


if __name__ == "__main__":
    timeline, components, returns, exposure = study()
    for name, table in [("timeline",timeline),("holding_links",components),("descriptive_returns",returns),("exposure",exposure)]:
        table.to_csv(OUT/f"{name}.csv",index=False,encoding="utf-8-sig")
    figures(timeline,exposure)
