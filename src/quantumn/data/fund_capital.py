"""ETF capital records. Keep exchange shares and period flows as separate series."""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
from uuid import uuid4

import requests

from .etf_sessions import SHANGHAI


def shares(value, multiplier=1):
    if value in (None,"","---","--","-"):
        return None
    try:
        number = Decimal(str(value).replace(",","")) * multiplier
    except InvalidOperation as exc:
        raise ValueError("无法解析份额") from exc
    if not number.is_finite() or number < 0:
        raise ValueError("份额异常")
    return int(number) if number == int(number) else float(number)


def flows(code):
    url = f"https://fundf10.eastmoney.com/gmbd_{code}.html"
    r = requests.get("https://fundf10.eastmoney.com/FundArchivesDatas.aspx",
                     params=dict(type="gmbd",mode=1,code=code,rt="0.312"),
                     headers={"Referer":url,"User-Agent":"Mozilla/5.0"},timeout=(5,15))
    r.raise_for_status()
    text = r.content.decode("utf-8-sig")
    match = re.search(r'"data"\s*:\s*(?=\[)',text)
    if not match:
        raise ValueError("规模变动表缺少数据字段")
    records,_ = json.JSONDecoder(parse_float=Decimal).raw_decode(text,match.end())
    result = []
    for row in records:
        if row["BZDM"] != code:
            raise ValueError("基金代码不匹配")
        purchased, redeemed = shares(row.get("QJSG")), shares(row.get("QJSH"))
        net = None if None in (purchased,redeemed) else purchased-redeemed
        result.append(dict(date=date.fromisoformat(row["FSRQ"]).isoformat(),
                           subscriptions=purchased,redemptions=redeemed,net_subscriptions=net,
                           closing_shares=shares(row.get("QMZFE")),assets_cny=shares(row.get("QMJZC")),
                           source=url))
    return result


def exchange_snapshot(root, day, refresh=False):
    """One entire SSE session per file. Never persist a missing or mismatched response."""
    stamp = date.fromisoformat(day).isoformat()
    file = Path(root).parent/"market_cache"/"sse_shares"/(stamp+".json")
    if not refresh and file.is_file():
        packet = json.loads(file.read_bytes())
        if packet["date"] != stamp:
            raise ValueError("缓存日期与请求不符")
        return packet
    response = requests.get("https://query.sse.com.cn/commonQuery.do",
        params={"sqlId":"COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L","STAT_DATE":stamp,
                "isPagination":"true","pageHelp.pageSize":10000,"pageHelp.pageNo":1},
        headers={"Referer":"https://www.sse.com.cn/","User-Agent":"Mozilla/5.0"},timeout=(5,15))
    response.raise_for_status()
    payload = response.json()
    rows = payload["result"]
    if not rows:
        return None
    if len(rows) < int((payload.get("pageHelp") or {}).get("total") or 0):
        raise ValueError("交易所份额表分页不完整")
    values = {}
    for row in rows:
        code = row["SEC_CODE"]
        if row["STAT_DATE"] != stamp or code in values:
            raise ValueError("上交所份额表日期或代码重复异常")
        values[code] = row["TOT_VOL"]
    packet = dict(date=stamp,source=response.url,values=values,
                  obtained_at=datetime.now(SHANGHAI).isoformat(timespec="seconds"))
    file.parent.mkdir(parents=True,exist_ok=True)
    tmp = file.with_suffix("."+uuid4().hex+".tmp")
    tmp.write_text(json.dumps(packet,ensure_ascii=False),encoding="utf8")
    tmp.replace(file)
    return packet


def daily_shares(root, symbol, days, refresh=False):
    records, failures = [], {}
    for day in days:
        try:
            packet = exchange_snapshot(root,day,refresh)
            if not packet:
                continue
            raw = packet["values"].get(symbol[2:])
            value = shares(raw,10000)
            if value is not None:
                records.append(dict(date=day,closing_shares=value,raw_10k=raw,
                                    obtained_at=packet["obtained_at"],source=packet["source"]))
        except (OSError,ValueError,KeyError,TypeError) as exc:
            failures[day] = type(exc).__name__
            if isinstance(exc,requests.HTTPError) and exc.response.status_code in (401,403,429):
                if not records:
                    raise
                break
    if not records and failures and len(failures)==len(days):
        raise ValueError("上交所份额查询失败：" + next(iter(failures.values())))
    return records,failures
