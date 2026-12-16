"""Date-window search over public issuer news pages."""
from datetime import datetime
import json
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup
import requests


def page(symbol, number):
    url = "https://vip.stock.finance.sina.com.cn/corp/go.php/vCB_AllNewsStock/symbol/"+symbol.lower()+".phtml"
    response = requests.get(url,params={"Page":number},headers={"User-Agent":"Mozilla/5.0"},timeout=(5,12))
    response.raise_for_status()
    doc = BeautifulSoup(response.content.decode("gb18030","replace"),"html.parser")
    title = doc.title.get_text(strip=True) if doc.title else ""
    if title.startswith("()个股资讯") and number>1:
        return []
    if symbol[2:] not in title or not doc.select_one(".datelist"):
        raise ValueError("新浪资讯页面与标的不符或无法解析")
    result = []
    for link in doc.select(".datelist a[href]"):
        match = re.search(r"([0-9]{4}-[0-9]{2}-[0-9]{2})\s+([0-9]{2}:[0-9]{2})",str(link.previous_sibling))
        if not match:
            continue
        day,clock = match.groups()
        datetime.fromisoformat(day+"T"+clock)
        result.append({"date":day,"新闻标题":link.get_text(strip=True),"发布时间":day+" "+clock,
                       "文章来源":"新浪财经个股资讯","新闻链接":urljoin(response.url,link["href"]),
                       "time_precision":"date" if clock=="00:00" else "minute"})
    if not result:
        raise ValueError("页面没有可核对时间的新闻")
    return result


def eastmoney_page(symbol, number):
    opts = dict(searchScope="default", sort="time", pageIndex=number, pageSize=100,
                preTag="<em>", postTag="</em>")
    data = dict(uid="", keyword=symbol[2:], type=["cmsArticleWebOld"], client="web",
                clientType="web", clientVersion="curr", param={"cmsArticleWebOld": opts})
    response = requests.get("https://search-api-web.eastmoney.com/search/jsonp",
                            params={"cb":"cb", "param":json.dumps(data)},
                            headers={"User-Agent":"Mozilla/5.0",
                                     "Referer":"https://so.eastmoney.com/news/s?keyword="+symbol[2:]},
                            timeout=(5, 12))
    response.raise_for_status()
    text = response.text.strip()
    packet = json.loads(text[text.index("(")+1:text.rindex(")")])
    if packet["code"] != 0:
        raise ValueError("东财新闻检索失败")
    rows = []
    for item in packet["result"]["cmsArticleWebOld"]:
        timestamp = datetime.fromisoformat(item["date"])
        code = str(item["code"])
        if not code.isdigit():
            raise ValueError("未识别东财文章编号")
        rows.append({"date":timestamp.date().isoformat(), "发布时间":timestamp.isoformat(sep=" "),
                     "新闻标题":re.sub("</?em>", "", item["title"]),
                     "新闻内容":re.sub("</?em>", "", item.get("content") or ""),
                     "文章来源":item.get("mediaName"), "time_precision":"second",
                     "新闻链接":f"https://finance.eastmoney.com/a/{code}.html"})
    return rows


def announcements(symbol, start, end):
    rows, seen = [], set()
    number = 1
    while True:
        response = requests.get("https://np-anotice-stock.eastmoney.com/api/security/ann",
                                params=dict(sr=-1, page_size=50, page_index=number, ann_type="A",
                                            stock_list=symbol[2:], begin_time=start, end_time=end),
                                timeout=(5, 15))
        response.raise_for_status()
        data = response.json()["data"]
        old = len(seen)
        for item in data["list"]:
            code = item["art_code"]
            seen.add(code)
            day = datetime.fromisoformat(item["notice_date"]).date().isoformat()
            if not start <= day <= end or not re.fullmatch(r"AN\d+", code):
                continue
            if not any(c["stock_code"] == symbol[2:] for c in item["codes"]):
                continue
            rows.append({"date":day, "代码":symbol[2:], "公告标题":item["title"], "公告时间":day,
                         "公告链接":f"https://data.eastmoney.com/notices/detail/{symbol[2:]}/{code}.html"})
        if number*50 >= int(data["total_hits"]):
            return rows
        if len(seen) == old:
            raise ValueError("公告分页未取得新记录")
        number += 1


def history(symbol,start,end,reader=None):
    """Seek the first overlapping page, then read consecutive pages to the lower bound."""
    pages = {}
    def read(n):
        if n not in pages:
            rows = (reader or page)(symbol,n)
            if rows and any(rows == old for old in pages.values()):
                return []
            pages[n] = rows
        return pages[n]

    first = read(1)
    if not first:
        return []
    low, high = 0,1
    while (rows := read(high)) and min(r["date"] for r in rows)>end:
        low,high = high,high*2
    while high-low>1:
        middle = (low+high)//2
        rows = read(middle)
        if rows and min(r["date"] for r in rows)>end:
            low = middle
        else:
            high = middle
    # Include boundary pages to distinguish an empty interval from a missing archive.
    result = list(first)
    if low>1:
        result.extend(read(low))
    n = high
    while rows := read(n):
        if n!=1:
            result.extend(rows)
        if min(r["date"] for r in rows)<start:
            break
        n+=1
    return result


def unique_news(rows):
    seen = {}
    for row in rows:
        url = (row.get("新闻链接") or row.get("公告链接") or row.get("url") or "").strip()
        title = row.get("新闻标题") or row.get("公告标题") or row.get("title") or ""
        if "公告标题" in row and row.get("provider") == "eastmoney":
            title = re.sub(r"^[^:：]{1,12}[:：]", "", title)
        title = re.sub(r"\s+","",title)
        keys = {(row["date"],title)}
        if url:
            keys.add(url)
        previous = next((seen[k] for k in keys if k in seen), None)
        if previous is None:
            previous = row
            yield row
        elif url:
            previous.setdefault("alternates", []).append(dict(provider=row.get("provider"), url=url))
        for key in keys:
            seen[key] = previous
