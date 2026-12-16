"""Optional online feeds. Failures are recorded separately from empty responses."""
from datetime import datetime, timezone
import os
import re

import requests

from quantumn.data.etf_research import INDEX, SHANGHAI
from quantumn.data.etf_research_market import market_history, nav_history, tracking_history

FEEDS = {"tencent": "腾讯行情（东财日线备用）", "eastmoney": "东方财富个股新闻", "baostock": "BaoStock 财务指标",
         "tushare": "Tushare 行情、份额、财报、快讯", "finnhub": "Finnhub 海外公司新闻",
         "alpha-vantage": "Alpha Vantage 海外公司新闻", "funddata": "中证跟踪指数、天天基金净值"}

class ProviderError(ValueError):
    """A diagnostic constructed locally, safe to include in a research report."""


def latest_profit_report(bs, symbol, cutoff):
    quarter = cutoff.year * 4 + (cutoff.month - 1) // 3 - 1
    for q in (quarter, quarter - 1):
        record = bs.query_profit_data(code=symbol, year=q // 4, quarter=q % 4 + 1)
        if record.error_code != "0":
            raise ProviderError(f"BaoStock 查询失败，代码 {record.error_code}")
        if record.next():
            row = dict(zip(record.fields, record.get_row_data(), strict=True))
            if row.get("pubDate") and row["pubDate"] < cutoff.date().isoformat():
                return row


def supplement(bundle, feeds, overseas=()):
    online = bundle["online"] = {}
    holdings = (bundle["disclosed_holdings"] or {}).get("holdings", [])
    ticker = bundle["ticker"]
    cutoff = datetime.fromisoformat(bundle["as_of"])
    start, day = bundle["start"], cutoff.date().isoformat()
    terms = [ticker, {"588170": "半导体", "588060": "科创", "515050": "5G"}[ticker]]
    terms += [h["name"] for h in holdings]
    news_seen = {item["title"]: item for item in bundle["news"]}
    if feeds:
        bundle["retrieved_at"] = datetime.now(SHANGHAI).isoformat()

    def collect(name, fetch):
        try:
            result = fetch()
        except (ValueError, ImportError, OSError, RuntimeError, KeyError, TypeError, IndexError) as exc:
            reason = type(exc).__name__
            if isinstance(exc, requests.HTTPError) and exc.response is not None:
                reason = f"HTTP {exc.response.status_code}"
            elif isinstance(exc, ProviderError):
                reason = str(exc)
            bundle["gaps"].append(f"{name}: {reason}，渠道不可用")
            return
        online[name] = result
        return result

    def news(title, published, source, url="", body="", *, feed):
        title = str(title).strip() or str(body)[:100]
        stamp = datetime.fromisoformat(str(published))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=SHANGHAI)
        if start <= stamp.astimezone(SHANGHAI).date().isoformat() and stamp <= cutoff and title:
            if title in news_seen:
                copies = news_seen[title].setdefault("other_sources", [])
                copy = {"source": source, "url": url, "published": stamp.isoformat(), "feed": feed}
                if copy not in copies:
                    copies.append(copy)
            else:
                item = {"title": title, "published": stamp.isoformat(), "source": source, "url": url,
                        "excerpt": str(body)[:400], "obtained_at": datetime.now(SHANGHAI).isoformat(), "feed": feed}
                bundle["news"].append(item)
                news_seen[title] = item

    closes = {r["date"]: float(r["close"]) for r in bundle["prices"]}
    if "tencent" in feeds:
        coverage = bundle["market_coverage"] = {}
        for symbol in ["sh" + code for code in INDEX] + ["sh000300"]:
            observed = {}
            counts = {}
            expected = set(closes) | {day}
            for provider in ("tencent", "eastmoney"):
                values = collect(f"{provider}/{symbol}", lambda: market_history(symbol, start, day, provider)) or []
                counts[provider] = len(values)
                for r in values:
                    observed.setdefault(r["date"], r)
                if expected.issubset(observed):
                    break
            missing = sorted(expected - observed.keys())
            coverage[symbol] = {"rows": len(observed), "latest": max(observed, default=None),
                                "provider_rows": counts, "missing_dates": missing}
            if missing:
                bundle["gaps"].append(f"{symbol} 在线行情未覆盖 {len(missing)} 个预期日期，最近一个为 {missing[-1]}")
            if symbol == "sh" + ticker:
                for d, r in observed.items():
                    closes.setdefault(d, r["close"])

    if "funddata" in feeds:
        index = INDEX[ticker]
        for section, source, fetch in (
            ("tracking_index", f"csindex/{index}", lambda: tracking_history(index, start, day)),
            ("nav", f"eastmoney/nav/{ticker}", lambda: nav_history(ticker, start, day, closes)),
        ):
            available = {r["date"]: r for r in bundle[section]}
            for r in collect(source, fetch) or []:
                available.setdefault(r["date"], r)
            bundle[section] = [available[d] for d in sorted(available)]
            expected = {d for d in closes if section == "tracking_index" or d < day}
            missing = sorted(expected - available.keys())
            if missing:
                bundle["gaps"].append(f"{section} 未覆盖 {len(missing)} 个行情日期，最近一个为 {missing[-1]}")

    if "baostock" in feeds:
        def company_metrics():
            import baostock as bs
            def login():
                status = bs.login()
                if status.error_code != "0":
                    raise ProviderError(f"BaoStock 登录失败，代码 {status.error_code}")

            login()
            try:
                result = []
                for h in holdings:
                    code = h["stock"]
                    symbol = ("sh." if code.startswith("6") else "sz.") + code
                    try:
                        row = latest_profit_report(bs, symbol, cutoff)
                    except (ProviderError, OSError):
                        # Reconnect once. A single failed issuer must not discard earlier rows.
                        try:
                            login()
                            row = latest_profit_report(bs, symbol, cutoff)
                        except (ProviderError, OSError) as exc:
                            reason = str(exc) if isinstance(exc, ProviderError) else type(exc).__name__
                            bundle["gaps"].append(f"baostock/{symbol}: {reason}")
                            continue
                    if row:
                        result.append(row)
                    else:
                        bundle["gaps"].append(f"baostock/{symbol}: 最近两个已结束季度未返回当时已披露的盈利数据")
                return result
            finally:
                bs.logout()
        collect("baostock/profit", company_metrics)

    if "eastmoney" in feeds:
        def company_news(stock):
            import akshare
            records = akshare.stock_news_em(symbol=stock).to_dict("records")
            for r in records:
                news(r["新闻标题"], r["发布时间"], str(r["文章来源"]), str(r["新闻链接"]), r["新闻内容"], feed="eastmoney")
            times = sorted(str(r["发布时间"]) for r in records)
            return {"received": len(records), "channel": "AKShare/东方财富",
                    "oldest_returned": times[0] if times else None, "latest_returned": times[-1] if times else None,
                    "coverage": "个股接口近期返回窗口，历史新闻可能不全"}

        for h in holdings:
            collect("eastmoney/" + h["stock"], lambda: company_news(h["stock"]))
        if not holdings:
            bundle["gaps"].append("东方财富个股新闻缺少已披露的持仓名单")

    finnhub_key = os.getenv("FINNHUB_API_KEY")
    alpha_key = os.getenv("ALPHA_VANTAGE_API_KEY")
    if "finnhub" in feeds and not finnhub_key:
        bundle["gaps"].append("Finnhub 未配置 FINNHUB_API_KEY")
    if "alpha-vantage" in feeds and not alpha_key:
        bundle["gaps"].append("Alpha Vantage 未配置 ALPHA_VANTAGE_API_KEY")
    for symbol in overseas:
        if "finnhub" in feeds and finnhub_key:
            def finnhub():
                response = requests.get("https://finnhub.io/api/v1/company-news",
                    params={"symbol": symbol, "from": start, "to": day},
                    headers={"X-Finnhub-Token": finnhub_key}, timeout=(5, 20))
                response.raise_for_status()
                records = response.json()
                for r in records:
                    news(r["headline"], datetime.fromtimestamp(r["datetime"], timezone.utc),
                         r["source"] + "/Finnhub/" + symbol, r["url"], r.get("summary", ""), feed="finnhub")
                return {"received": len(records)}
            collect("finnhub/" + symbol, finnhub)
        if "alpha-vantage" in feeds and alpha_key:
            def alpha_vantage():
                response = requests.get("https://www.alphavantage.co/query", params={
                    "function": "NEWS_SENTIMENT", "tickers": symbol, "apikey": alpha_key,
                    "time_from": datetime.fromisoformat(start).replace(tzinfo=SHANGHAI).astimezone(timezone.utc).strftime("%Y%m%dT%H%M"),
                    "time_to": cutoff.astimezone(timezone.utc).strftime("%Y%m%dT%H%M")}, timeout=(5, 20))
                response.raise_for_status()
                payload = response.json()
                if "feed" not in payload:
                    reason = str(payload.get("Information") or payload.get("Note") or "").lower()
                    if "premium" in reason:
                        raise ProviderError("NEWS_SENTIMENT 需要 Premium 权限")
                    if "limit" in reason or "frequency" in reason:
                        raise ProviderError("API 调用额度或频次受限")
                    raise ProviderError("服务未返回新闻列表，请核对密钥和接口权限")
                records = payload["feed"]
                for r in records:
                    stamp = datetime.strptime(r["time_published"], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
                    news(r["title"], stamp, r["source"] + "/Alpha Vantage/" + symbol, r["url"], r["summary"], feed="alpha-vantage")
                return {"received": len(records)}
            collect("alpha-vantage/" + symbol, alpha_vantage)

    if "tushare" not in feeds:
        return
    token = os.getenv("TUSHARE_TOKEN")
    if not token:
        bundle["gaps"].append("Tushare 未配置 TUSHARE_TOKEN")
        return

    def query(api, fields, **params):
        response = requests.post("https://api.tushare.pro", json={"api_name": api, "token": token,
            "params": params, "fields": fields}, timeout=(5, 20), allow_redirects=False)
        response.raise_for_status()
        payload = response.json()
        if payload["code"] != 0:
            code = int(payload["code"])
            raise ProviderError(f"Tushare 接口错误码 {code}")
        result = payload["data"]
        return [dict(zip(result["fields"], row, strict=True)) for row in result["items"]]

    dates = {"start_date": start.replace("-", ""), "end_date": day.replace("-", "")}
    for api, fields in [("fund_daily", "ts_code,trade_date,close,pct_chg,amount"),
                        ("fund_share", "ts_code,trade_date,fd_share"),
                        ("fund_nav", "ts_code,nav_date,ann_date,unit_nav")]:
        def fund_data():
            result = query(api, fields, ts_code=ticker + ".SH", **dates)
            date_field = "nav_date" if api == "fund_nav" else "trade_date"
            eligible = [r for r in result if dates["start_date"] <= str(r[date_field]) <= dates["end_date"]]
            if api == "fund_nav":
                return [r for r in eligible if r.get("ann_date") and r["ann_date"] < dates["end_date"]]
            if api == "fund_share":
                return [r for r in eligible if r[date_field] < dates["end_date"]]
            return eligible
        collect("tushare/" + api, fund_data)

    for h in holdings:
        code = h["stock"]
        symbol = code + (".SH" if code.startswith("6") else ".SZ")
        for api, metrics in [("income", "revenue,n_income_attr_p"), ("balancesheet", "total_assets,total_liab"),
                             ("cashflow", "n_cashflow_act")]:
            def statement():
                records = query(api, "ts_code,end_date,ann_date,f_ann_date," + metrics, ts_code=symbol,
                                end_date=dates["end_date"])
                eligible = [r for r in records if len(str(r.get("f_ann_date") or r.get("ann_date") or "")) == 8
                            and str(r.get("f_ann_date") or r["ann_date"]) < dates["end_date"]]
                return sorted(eligible, key=lambda r: (r["end_date"], r.get("f_ann_date") or r["ann_date"]), reverse=True)[:1]
            collect(f"tushare/{symbol}/{api}", statement)

    for outlet in ("cls", "yicai", "wallstreetcn", "sina", "10jqka"):
        def briefs():
            records = query("news", "datetime,title,content", src=outlet, start_date=start + " 00:00:00",
                            end_date=cutoff.strftime("%Y-%m-%d %H:%M:%S"))
            for r in records:
                if any(term in str(r["title"]) + str(r["content"]) for term in terms):
                    news(r["title"] or "", r["datetime"], "Tushare/" + outlet, body=r["content"], feed="tushare")
            return {"received": len(records), "coverage": "接口返回窗口，非完整新闻档案"}
        collect("tushare/news/" + outlet, briefs)


def feed_result(bundle, args):
    live = bool(bundle.get("online_enabled"))

    feed = args.get("feed")
    if feed not in FEEDS:
        raise ValueError("请选择目录中的数据源")
    symbol = args.get("symbol", "")
    if feed in ("finnhub", "alpha-vantage") and not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", symbol):
        raise ValueError("海外资讯需指定产业链公司代码，例如 NVDA")
    prefixes = {"funddata": ("csindex/", "eastmoney/nav/"), "tencent": ("tencent/", "eastmoney/sh")}
    if live:
        bundle = dict(bundle, news=[], gaps=[], tracking_index=list(bundle.get("tracking_index", [])),
                      nav=list(bundle.get("nav", [])))
        supplement(bundle, [feed], (symbol,) if symbol else ())
    data = {}
    for key, value in bundle.get("online", {}).items():
        if not key.startswith(prefixes.get(feed, (feed + "/",))):
            continue
        if feed == "eastmoney" and not re.fullmatch(r"eastmoney/\d{6}", key):
            continue
        if symbol and key.split("/")[-1] != symbol:
            continue
        data[key] = value if feed in ("funddata", "tencent") or not isinstance(value, list) else value[-20:]
    if feed == "funddata" and bundle.get("ticker"):
        ticker = bundle["ticker"]
        for name, key in (("tracking_index", "csindex/" + INDEX[ticker]), ("nav", "eastmoney/nav/" + ticker)):
            if symbol and key.split("/")[-1] != symbol:
                continue
            rows = {r["date"]: r for r in data.get(key, [])}
            rows.update({r["date"]: r for r in bundle.get(name, [])})
            if rows:
                data[key] = [rows[d] for d in sorted(rows)]
    news = []
    for row in bundle.get("news", []):
        source = row.get("source", "").lower()
        via = row.get("feed")
        if not via:  # Reports written before the feed was stored separately from the publisher.
            if "/finnhub/" in source:
                via = "finnhub"
            elif "/alpha vantage/" in source:
                via = "alpha-vantage"
            elif source.startswith("tushare/"):
                via = "tushare"
            elif row.get("obtained_at") and "eastmoney" in bundle.get("event_capture", {}).get("feeds", []):
                via = "eastmoney"
        if via == feed and (not symbol or source.endswith("/" + symbol.lower())):
            news.append(row)
    result = dict(feed=feed, data=data, news=sorted(news, key=lambda n: n["published"], reverse=True)[:20],
                  gaps=bundle.get("gaps", []) if live else [g for g in bundle.get("gaps", []) if feed in g.lower()])
    if not data and not news:
        result["gap"] = "该窗口没有取得此渠道的材料"
    return result
