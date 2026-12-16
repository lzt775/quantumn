"""Exchange-local five minute bars indexed by interval end."""
from datetime import datetime, timedelta
import math

import requests

from .etf_sessions import SHANGHAI


def session_times():
    return {f"{m//60:02}:{m%60:02}:00" for first in (9*60+30,13*60)
            for m in range(first+5,first+121,5)}


TIMES = session_times()


def historical(symbol,start,end):
    code = symbol[2:] + {"SH":".SS","SZ":".SZ"}[symbol[:2]]
    first = datetime.fromisoformat(start).replace(tzinfo=SHANGHAI)
    cursor = datetime.fromisoformat(end+"T15:05").replace(tzinfo=SHANGHAI)
    bars = {}
    with requests.Session() as client:
        client.headers.update({"Referer":"https://wallstreetcn.com/","User-Agent":"Mozilla/5.0"})
        while cursor>=first:
            response = client.get("https://api-ddc-wscn.awtmt.com/market/kline",params=dict(
                prod_code=code,period_type=300,tick_count=1500,adjust_price_type="none",
                timestamp=int(cursor.timestamp()),fields="tick_at,open_px,close_px,high_px,low_px,turnover_volume"),
                timeout=(5,20))
            response.raise_for_status()
            payload = response.json()["data"]
            lines = payload["candle"][code]["lines"]
            if not lines:
                break
            earliest = cursor
            for line in lines:
                item = dict(zip(payload["fields"],line,strict=True))
                stamp = datetime.fromtimestamp(item["tick_at"],SHANGHAI)
                if stamp>cursor:
                    raise ValueError("五分钟源返回请求时点之后的数据")
                earliest = min(earliest,stamp)
                if stamp < first or stamp.strftime("%H:%M:%S") not in TIMES:
                    continue
                row = dict(date=stamp.date().isoformat(), time=stamp.time().isoformat(),
                           volume=float(item["turnover_volume"]),adjustment="raw",
                           **{k:float(item[k+"_px"]) for k in ("open","high","low","close")})
                if stamp in bars and bars[stamp]!=row:
                    raise ValueError("同一时点出现冲突行情")
                bars[stamp]=row
            cursor = earliest-timedelta(seconds=1)
    return list(bars.values())


def by_session(rows):
    sessions = {}
    for row in rows:
        stamp = row["time"]
        if stamp not in TIMES:
            continue
        op,hi,lo,cl,v = [row[k] for k in ("open","high","low","close","volume")]
        if not all(map(math.isfinite,(op,hi,lo,cl,v))) or v<0 or not 0<lo<=min(op,cl)<=max(op,cl)<=hi:
            continue
        session = sessions.setdefault(row["date"],{})
        if stamp in session and row!=session[stamp]:
            raise ValueError("同一时点出现冲突行情")
        session[stamp]=row
    return sessions
