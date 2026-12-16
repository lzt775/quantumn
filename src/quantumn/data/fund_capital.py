"""ETF capital records. Keep exchange shares and period flows as separate series."""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import json
from io import BytesIO
from zipfile import BadZipFile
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
    if symbol.startswith("SZ"):
        return shenzhen_shares(root,symbol,days,refresh)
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


def shenzhen_file(start,end):
    import pandas as pd
    url = "https://www.szse.cn/market/fund/volume/etf/index.html"
    response = requests.get("https://www.szse.cn/api/report/ShowReport",
        params=dict(SHOWTYPE="xlsx",CATALOGID="scsj_fund_jjgm",TABKEY="tab1",
                    txtStart=start,txtEnd=end,jjlb="ETF"),
        headers={"Referer":url,"User-Agent":"Mozilla/5.0"},timeout=(5,30))
    response.raise_for_status()
    try:
        frame = pd.read_excel(BytesIO(response.content),dtype=str,engine="openpyxl")
    except BadZipFile as exc:
        raise ValueError("深交所未返回有效的份额文件") from exc
    result = {}
    for day,code,value in frame[["日期","基金代码","基金规模(份)"]].itertuples(index=False,name=None):
        day = date.fromisoformat(day[:10]).isoformat()
        if not start<=day<=end or not re.fullmatch("[0-9]{6}",code):
            raise ValueError("深交所返回日期或代码异常")
        values = result.setdefault(day,{})
        if code in values:
            raise ValueError("深交所份额表重复记录")
        values[code] = shares(value)
    return result,response.url


def shenzhen_shares(root,symbol,days,refresh):
    directory = Path(root).parent/"market_cache"/"szse_shares"
    directory.mkdir(parents=True,exist_ok=True)
    packets,months,errors = {},{},{}
    for day in days:
        file = directory/(day+".json")
        if not refresh and file.is_file():
            packet = json.loads(file.read_bytes())
            if packet["date"]!=day:
                raise ValueError("缓存日期与请求不符")
            packets[day] = packet
        else:
            months.setdefault(day[:7],[]).append(day)
    for missing in months.values():
        try:
            data,url = shenzhen_file(min(missing),max(missing))
        except (OSError,ValueError,KeyError,TypeError) as exc:
            errors.update({day:type(exc).__name__ for day in missing})
            if isinstance(exc,requests.HTTPError) and exc.response.status_code in (401,403,429):
                if not packets:
                    raise
                break
            continue
        stamp = datetime.now(SHANGHAI).isoformat(timespec="seconds")
        for day in missing:
            if not data.get(day):
                continue
            packet = dict(date=day,values=data[day],source=url,obtained_at=stamp)
            tmp = directory/(uuid4().hex+".tmp")
            tmp.write_text(json.dumps(packet),encoding="utf8")
            tmp.replace(directory/(day+".json"))
            packets[day] = packet
    if errors and len(errors)==len(days):
        raise ValueError("深交所份额查询失败：" + next(iter(errors.values())))
    return [dict(date=d,closing_shares=p["values"][symbol[2:]],obtained_at=p["obtained_at"],source=p["source"])
            for d,p in packets.items() if p["values"].get(symbol[2:]) is not None],errors
