"""Public market and disclosure adapters shared by the tool bench and CLI."""
from datetime import date, timedelta
import json
import math
from pathlib import Path
import re
import subprocess

import requests

from quantumn.runtime import interpreter
from .binary_quotes import read_binary_slice
from .etf_research_market import market_history, nav_history


def calendar(root, name="day"):
    return (root / "calendars" / (name + ".txt")).read_text(encoding="utf8").split()


def local_bars(root, symbol, start, end):
    days = calendar(root)
    selected = [d for d in days if start <= d <= end]
    if not selected:
        return []
    first = days.index(selected[0])
    fields = ("open", "high", "low", "close", "volume", "amount")
    data = {field: read_binary_slice(root, symbol, field, first, first + len(selected))
            for field in fields if (root / "features" / symbol.lower() / (field + ".day.bin")).is_file()}
    if "close" not in data:
        return []
    return [dict(date=d, **{k: float(v[i]) if math.isfinite(v[i]) else None for k, v in data.items()})
            for i, d in enumerate(selected) if math.isfinite(data["close"][i])]


POOLS = {"SH000300": "csi300", "SH000905": "csi500", "SH000852": "csi1000", "SH000906": "csi800"}


def constituents(root, symbol, end):
    days = calendar(root)
    if not days[0] <= end <= days[-1]:
        return []
    day = max(d for d in days if d <= end)
    path = root / "instruments" / (POOLS[symbol] + ".txt")
    return [dict(date=day, symbol=code, since=begin)
            for code, begin, stop in map(str.split, path.read_text().splitlines()) if begin <= day <= stop]


def online_bars(symbol, start, end, source, adjustment=""):
    if source == "sina":
        response = requests.get("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData",
                                params=dict(symbol=symbol.lower(), scale=240, ma="no", datalen=1023),
                                timeout=(5, 15))
        response.raise_for_status()
        for record in response.json() or []:
            day = date.fromisoformat(record["day"]).isoformat()
            if start <= day <= end:
                op, hi, lo, cl = (float(record[k]) for k in ("open","high","low","close"))
                if not 0 < lo <= min(op,cl) <= max(op,cl) <= hi or not math.isfinite(hi):
                    raise ValueError("新浪日线价格异常")
                yield dict(date=day, open=op, high=hi, low=lo, close=cl, source=response.url)
        return
    # Keep each request within Tencent's 640-bar response size.
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    while first <= last:
        stop = min(first + timedelta(days=599), last)
        yield from market_history(symbol.lower(), first.isoformat(), stop.isoformat(), source, adjustment)
        first = stop + timedelta(days=1)


def minutes(symbol):
    response = requests.get("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData",
                            params=dict(symbol=symbol.lower(), scale=5, ma="no", datalen=5000), timeout=(5, 15))
    response.raise_for_status()
    for row in response.json() or []:
        yield dict(date=row["day"][:10], time=row["day"][11:],
                   **{key: float(row[key]) for key in ("open", "high", "low", "close", "volume")})


def disclosure_rows(tool, symbol, start, end):
    python = interpreter("tradingagents-cn", "ETF_RESEARCH_PYTHON")
    cmd = [python, "-X", "utf8", str(Path(__file__).with_name("market_worker.py")), tool, symbol, start, end]
    proc = subprocess.run(cmd, capture_output=True, encoding="utf8", timeout=70)
    if proc.returncode:
        reason = proc.stderr.strip().splitlines()[-1:] or ["worker stopped"]
        raise ValueError("数据进程异常 · " + reason[0].split(":")[0][:80])
    for row in json.loads(proc.stdout):
        if tool == "industry":
            if str(row["证券代码"]).zfill(6) != symbol[2:]:
                raise ValueError("行业归属代码不匹配")
            day = date.fromisoformat(row["变更日期"][:10]).isoformat()
            row = {"分类标准":row["分类标准"],"行业编码":row["行业编码"],
                   "行业门类":row.get("行业门类"),"行业大类":row.get("行业大类"),**row}
        elif tool == "business":
            if str(row["股票代码"]).zfill(6) != symbol[2:]:
                raise ValueError("主营构成代码不匹配")
            day = date.fromisoformat(row["报告日期"][:10]).isoformat()
            for field in ("收入比例","成本比例","利润比例","毛利率"):
                value = row.pop(field,None)
                row[field+"（%）"] = None if value is None else round(value*100,6)
        elif tool == "us_daily":
            day = date.fromisoformat(row.pop("date")[:10]).isoformat()
            op,hi,lo,cl = [float(row[k]) for k in ("open","high","low","close")]
            if not all(map(math.isfinite,(op,hi,lo,cl))) or not 0<lo<=min(op,cl)<=max(op,cl)<=hi:
                continue
            row.update(adjustment="raw",currency="USD",source=f"https://stock.finance.sina.com.cn/usstock/quotes/{symbol}.html")
        elif tool == "holdings":
            year, q = re.search(r"(\d{4})年([1-4])季度", row["季度"]).groups()
            day = year + ("-03-31", "-06-30", "-09-30", "-12-31")[int(q) - 1]
        elif tool == "news":
            day = row["发布时间"][:10]
        elif tool == "disclosures":
            if str(row["代码"]).zfill(6) != symbol[2:]:
                continue
            day = row["公告时间"][:10]
        else:
            if not row.get("公告日期"):
                continue
            day = date.fromisoformat(str(row["公告日期"])).isoformat()
            row["报告期"] = date.fromisoformat(str(row["报告日"])).isoformat()
            if row["报告期"] > day:
                raise ValueError("财报报告日晚于披露日期")
            required = {"income":["营业收入","净利润","归属于母公司所有者的净利润"],
                        "balance":["资产总计","负债合计"],
                        "cashflow":["经营活动产生的现金流量净额","投资活动产生的现金流量净额","筹资活动产生的现金流量净额"]}[tool]
            row = {"报告期":row["报告期"],"类型":row.get("类型"),"币种":row.get("币种"),
                   **{key:row.get(key) for key in required},
                   "缺失核心字段":"、".join(k for k in required if row.get(k) is None),**row}
        yield dict(date=day, **row)


def fund_announcements(code, start, end):
    items = []
    page = 1
    while True:
        response = requests.get("https://api.fund.eastmoney.com/f10/JJGG", timeout=(5, 20),
            headers={"Referer": f"https://fundf10.eastmoney.com/jjgg_{code}_0.html", "User-Agent":"Mozilla/5.0"},
            params=dict(fundcode=code, type=0, pageIndex=page, pageSize=100))
        response.raise_for_status()
        packet = response.json()
        if packet["ErrCode"] != 0:
            raise ValueError("天天基金公告接口返回错误")
        batch = packet["Data"] or []
        for row in batch:
            day = row["PUBLISHDATE"][:10]
            if row["FUNDCODE"] == code and start <= day <= end:
                items.append(dict(title=row["TITLE"], published_date=day,
                    url=f"https://fund.eastmoney.com/gonggao/{code},{row['ID']}.html"))
        if not batch or min(row["PUBLISHDATE"][:10] for row in batch) < start or page * 100 >= packet["TotalCount"]:
            break
        page += 1
    return items


def fetch(root, tool, symbol, start, end, source):
    if tool == "counterparties":
        from .relationships import counterparties
        return counterparties(symbol)
    if tool.startswith("cn_"):
        from .macro import china_series
        return list(china_series(tool))
    if tool == "news":
        from .news_history import history, eastmoney_page
        return history(symbol, start, end, eastmoney_page if source == "eastmoney" else None)
    if tool == "disclosures" and source == "eastmoney":
        from .news_history import announcements
        return announcements(symbol, start, end)
    if tool == "treasury":
        from .macro import yields
        return list(yields(int(start[:4])))
    if tool == "macro":
        if source == "eastmoney":
            from .macro import usa_cpi
            return list(usa_cpi())
        from .macro import archive
        return archive()
    if tool == "fund_announcements":
        return [dict(date=r["published_date"], **r) for r in fund_announcements(symbol[2:], start, end)]
    if tool == "members":
        return constituents(root, symbol, end)
    if source == "qlib":
        return local_bars(root, symbol, start, end)
    if tool in ("daily","qfq","hfq"):
        return list(online_bars(symbol,start,end,source,"" if tool=="daily" else tool))
    if tool == "flows":
        from .fund_capital import flows
        return flows(symbol[2:])
    if tool == "minutes":
        if source=="wscn":
            from .intraday import historical
            return historical(symbol,start,end)
        return list(minutes(symbol))
    if tool == "nav":
        next_day = (date.fromisoformat(end) + timedelta(days=1)).isoformat()
        return nav_history(symbol[2:], start, next_day, {})
    return list(disclosure_rows(tool, symbol, start, end))
