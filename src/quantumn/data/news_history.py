"""Date-window search over public issuer news pages."""
from datetime import datetime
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


def history(symbol,start,end):
    """Seek the first overlapping page, then read consecutive pages to the lower bound."""
    pages = {}
    def read(n):
        if n not in pages:
            rows = page(symbol,n)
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
    seen = set()
    for row in rows:
        url = row["新闻链接"].strip()
        title = re.sub(r"\s+","",row["新闻标题"])
        keys = {(row["date"],title)}
        if url:
            keys.add(url)
        if seen.isdisjoint(keys):
            yield row
        seen.update(keys)
