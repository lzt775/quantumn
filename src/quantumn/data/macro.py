"""Market-wide observations. Quote dates and publication times have distinct meanings."""
import csv
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from io import StringIO
import math
from pathlib import Path
import re

from bs4 import BeautifulSoup
import requests

from .etf_sessions import SHANGHAI


def china_series(tool):
    columns = {
        "cn_cpi":{"NATIONAL_SAME":"cpi_yoy_pct","NATIONAL_SEQUENTIAL":"cpi_mom_pct"},
        "cn_ppi":{"BASE_SAME":"ppi_yoy_pct","BASE":"ppi_index"},
        "cn_pmi":{"MAKE_INDEX":"manufacturing_pmi","NMAKE_INDEX":"nonmanufacturing_pmi"},
    }[tool]
    name = tool.removeprefix("cn_")
    response = requests.get("https://datacenter-web.eastmoney.com/api/data/v1/get",params={
        "reportName":"RPT_ECONOMY_"+name.upper(),"columns":"REPORT_DATE,TIME,"+",".join(columns),
        "sortColumns":"REPORT_DATE","sortTypes":"-1","pageSize":2000,"pageNumber":1,
        "source":"WEB","client":"WEB"},timeout=(5,15))
    response.raise_for_status()
    result = response.json()["result"]
    if int(result.get("pages",1))>1:
        raise ValueError("宏观序列分页未取全")
    for row in result["data"]:
        d = date.fromisoformat(row["REPORT_DATE"][:10])
        fields = {alias:float(row[k]) if row[k] not in (None,"") else None for k,alias in columns.items()}
        if any(v is not None and not math.isfinite(v) for v in fields.values()):
            raise ValueError("宏观序列包含非有效数值")
        yield dict(date=d.replace(day=monthrange(d.year,d.month)[1]).isoformat(),**fields,
                   reference_month=d.isoformat()[:7],published=None,source=f"https://data.eastmoney.com/cjsj/{name}.html")


def usa_cpi():
    response = requests.get("https://datacenter-web.eastmoney.com/api/data/v1/get", params={
        "reportName":"RPT_ECONOMICVALUE_USA","columns":"ALL","filter":'(INDICATOR_ID="EMG00000733")',
        "sortColumns":"REPORT_DATE","sortTypes":"-1","source":"WEB","client":"WEB","pageSize":2000},
        timeout=(5,15))
    response.raise_for_status()
    result = response.json()["result"]
    if int(result["pages"]) != 1:
        raise ValueError("美国 CPI 分页未完整读取")
    for r in result["data"]:
        if not r["PUBLISH_DATE"]:
            continue
        published = date.fromisoformat(r["PUBLISH_DATE"][:10])
        if published > datetime.now(SHANGHAI).date():
            continue
        month = date.fromisoformat(r["REPORT_DATE"][:10]).isoformat()[:7]
        value = None if r["VALUE"] is None else float(r["VALUE"])
        if r["INDICATOR_ID"] != "EMG00000733" or (value is not None and not math.isfinite(value)):
            raise ValueError("CPI 数据口径异常")
        yield dict(date=published.isoformat(), reference_month=month, time_precision="date",
                   category="美国通胀",title=f"美国 {month} CPI", cpi_yoy_pct=value,
                   detail="非季调同比缺失" if value is None else f"非季调同比 {value:g}%",
                   source="https://data.eastmoney.com/cjsj/foreign_0_12.html")


def yields(year):
    url = f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{year}/all"
    response = requests.get(url,params={"type":"daily_treasury_yield_curve","field_tdr_date_value":year,
                                        "page":"","_format":"csv"},timeout=(5,20))
    response.raise_for_status()
    reader = csv.DictReader(StringIO(response.content.decode("utf-8-sig")))
    if not {"Date","2 Yr","10 Yr"} <= set(reader.fieldnames or []):
        raise ValueError("美国财政部收益率曲线字段不完整")
    for row in reader:
        day = datetime.strptime(row["Date"],"%m/%d/%Y").date()
        if day.year!=year:
            raise ValueError("收益率表年份不匹配")
        rates = {name:float(row[field]) if row[field] not in ("","N/A") else None
                 for name,field in (("us2y_pct","2 Yr"),("us10y_pct","10 Yr"))}
        if any(v is not None and not math.isfinite(v) for v in rates.values()):
            raise ValueError("收益率字段无效")
        spread = None if None in rates.values() else round(100*(rates["us10y_pct"]-rates["us2y_pct"]),4)
        yield dict(date=day.isoformat(),**rates,spread_bp=spread,source=response.url)


def fed_statement(day):
    url = f"https://www.federalreserve.gov/newsevents/pressreleases/monetary{day:%Y%m%d}a.htm"
    response = requests.get(url,timeout=(5,15))
    response.raise_for_status()
    text = BeautifulSoup(response.content,"html.parser").get_text(" ",strip=True)
    match = re.search(r"For release at (\d{1,2}:\d\d) ([ap])\.m\. (EDT|EST)",text,re.I)
    if not match:
        raise ValueError("美联储公告未识别到公布时刻")
    clock = datetime.strptime(match[1]+match[2]+"m","%I:%M%p").time()
    tz = timezone(timedelta(hours=-4 if match[3].upper()=="EDT" else -5))
    stamp = datetime.combine(day,clock,tz).astimezone(SHANGHAI)
    line = re.search(r"(?:raise the |lower the |maintain the )?target range for the federal funds rate .{1,110}?percent\b",text,re.I)
    return dict(date=stamp.date().isoformat(),published=stamp.isoformat(),category="美国利率",
                title="美联储议息决议",detail=line[0] if line else "目标区间需核对原文",source=url)


def fed_dates():
    response = requests.get("https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",timeout=(5,15))
    response.raise_for_status()
    days = {date.fromisoformat(d) for d in re.findall(r'pressreleases/monetary(\d{8})a\.htm',response.text)}
    if not days:
        raise ValueError("美联储日历无可识别的决议")
    return sorted(days)


def archive():
    with Path(__file__).with_name("macro_events.csv").open(encoding="utf8",newline="") as stream:
        return list(csv.DictReader(stream))
