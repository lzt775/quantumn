"""Public ETF and index data used by the local research workflow."""
from datetime import datetime
import json
import math
import re

import requests

from quantumn.data.etf_research import SHANGHAI

# First published dates from the historical index archive; exclude backfilled pre-launch levels.
PUBLISHED = {"950125": "2024-07-26", "000688": "2020-07-23", "931079": "2019-04-25"}


def market_history(symbol, start, day, provider, adjustment=""):
    if adjustment not in ("","qfq","hfq"):
        raise ValueError("未知复权口径")
    if provider == "tencent":
        response = requests.get("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
                                params={"param": f"{symbol},day,{start},{day},640,{adjustment}"}, timeout=(5, 15))
        response.raise_for_status()
        records = response.json()["data"][symbol][adjustment+"day"]
    elif provider == "eastmoney":
        response = requests.get("https://push2his.eastmoney.com/api/qt/stock/kline/get", params={
            "secid": {"sh": "1.", "sz": "0."}[symbol[:2].lower()] + symbol[2:], "klt": 101,
            "fqt": {"":0,"qfq":1,"hfq":2}[adjustment], "beg": start.replace("-", ""),
            "end": day.replace("-", ""), "fields1": "f1,f2,f3", "fields2": "f51,f52,f53,f54,f55"},
            timeout=(5, 15))
        response.raise_for_status()
        data = response.json()["data"]
        if not data or data["code"] != symbol[2:]:
            raise ValueError("证券代码不匹配或缺行情")
        records = (line.split(",") for line in data["klines"])
    else:
        raise ValueError(provider)
    rows = []
    for r in records:
        if start <= r[0] <= day:
            op, close, high, low = map(float, r[1:5])
            if not all(map(math.isfinite, (op, close, high, low))) or not 0 < low <= min(close, op) <= max(close, op) <= high:
                raise ValueError("OHLC 数据异常")
            rows.append(dict(date=r[0], open=op, close=close, high=high, low=low, source=response.url))
    return rows


def tracking_history(code, start, day):
    response = requests.get("https://www.csindex.com.cn/csindex-home/perf/index-perf", params={
        "indexCode": code, "startDate": start.replace("-", ""), "endDate": day.replace("-", "")}, timeout=(5, 15))
    response.raise_for_status()
    records = []
    for row in response.json()["data"]:
        d = datetime.strptime(str(row["tradeDate"]), "%Y%m%d").date().isoformat()
        if max(start, PUBLISHED[code]) <= d <= day:
            close = float(row["close"])
            if row["indexCode"] != code or not math.isfinite(close) or close <= 0:
                raise ValueError("跟踪指数数据异常")
            records.append(dict(date=d, indexCode=code, close=close, changePct=row["changePct"], source_url=response.url))
    return records


def nav_history(ticker, start, day, closes):
    response = requests.get(f"https://fund.eastmoney.com/pingzhongdata/{ticker}.js", timeout=(5, 15))
    response.raise_for_status()
    match = re.search(rb"var\s+Data_netWorthTrend\s*=\s*(\[[^;]*?\]);", response.content)
    if not match:
        raise ValueError("缺净值数据")
    records = []
    for row in json.loads(match[1]):
        d = datetime.fromtimestamp(row["x"] / 1000, SHANGHAI).date().isoformat()
        if start <= d < day:
            value = float(row["y"])
            if not math.isfinite(value) or value <= 0:
                raise ValueError("单位净值异常")
            item = dict(date=d, unit_nav=value, source=response.url)
            if d in closes:
                item["premium_pct"] = round(100 * (closes[d] / value - 1), 3)
            records.append(item)
    return records
