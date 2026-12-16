"""Dated facts and read-only analyst tools for the local ETF workflow."""
import math
import re
from datetime import date, datetime

from quantumn.data.etf_research import INDEX
from quantumn.data.etf_attribution import attribution_facts
from quantumn.data.etf_research_market import tracking_history, nav_history, market_history


def price_series(bundle):
    online = bundle.get("online", {})
    ticker = bundle["ticker"]
    closes = {r["date"]: float(r["close"]) for r in bundle["prices"]}
    for vendor in ("tencent", "eastmoney"):
        for row in online.get(f"{vendor}/sh{ticker}", []):
            closes.setdefault(row["date"], float(row["close"]))
    for row in online.get("tushare/fund_daily", []):
        closes.setdefault(date.fromisoformat(row["trade_date"]).isoformat(), float(row["close"]))
    return closes


def pct(start, end):
    return round(100 * (end / start - 1), 5)


def financial_groups(stocks, filings):
    """Aggregate separately by reporting period and available metric for the disclosed top holdings."""
    weights = {h["stock"]: float(h["weight_pct"]) for h in stocks}
    groups = {}
    latest = {}
    for row in filings:
        if row["code"] in weights:
            key = row["period_end"], row["code"]
            if key not in latest or row["published_date"] > latest[key]["published_date"]:
                latest[key] = row
    for (period, code), row in sorted(latest.items()):
        metrics = groups.setdefault(period, {})
        for metric in ("net_profit", "operating_cash_flow"):
            value = (row["figures"].get(metric) or {}).get("current_cny")
            if value in (None, "") or not math.isfinite(float(value)):
                continue
            group = metrics.setdefault(metric, {"covered": 0, "negative_codes": [], "negative_weight_pct": 0.0})
            group["covered"] += 1
            if float(value) < 0:
                group["negative_codes"].append(code)
                group["negative_weight_pct"] = round(group["negative_weight_pct"] + weights[code], 4)
    return groups


def contradicts_financial_totals(text, verified):
    periods = verified.get("financial_groups", {})
    if len(periods) != 1:
        return False
    metrics = next(iter(periods.values()))
    # Only compare explicit summaries of the top holdings, not individual company figures.
    for sentence in re.split(r"[。！？\n]", text.replace("**", "")):
        if not re.search(r"前十(?:大)?", sentence):
            continue
        for metric, label in (("net_profit", "亏损"), ("operating_cash_flow", "(?:经营(?:性)?)?现金流为负")):
            if metric not in metrics:
                continue
            group = metrics[metric]
            for match in re.finditer(r"(\d+)\s*家(?:三季报)?\s*" + label, sentence):
                if int(match[1]) != len(group["negative_codes"]):
                    return True
                after = sentence[match.end():]
                weight = re.match(r"[（(、，,\s]*(?:合计)?(?:权重)?\s*约?\s*(\d+(?:\.\d+)?)\s*[%％]", after)
                if weight:
                    decimals = len(weight[1].partition(".")[2])
                    if abs(float(weight[1]) - group["negative_weight_pct"]) > 0.5 * 10 ** -decimals + 1e-7:
                        return True
    return False


def facts(bundle, allow_fill=False):
    day = bundle["as_of"][:10]
    closes = price_series(bundle)
    online = bundle.setdefault("online", {})
    if allow_fill:
        for symbol in ("sh" + bundle["ticker"], "sh000300"):
            available = {r["date"] for p in ("tencent", "eastmoney") for r in online.get(p + "/" + symbol, [])}
            if symbol.endswith(bundle["ticker"]):
                available.update(closes)
            if day not in available:
                for vendor in ("tencent", "eastmoney"):
                    key = vendor + "/" + symbol
                    try:
                        if key not in online:
                            online[key] = market_history(symbol, bundle["start"], day, vendor)
                        if any(r["date"] == day for r in online[key]):
                            break
                    except (OSError, ValueError, TypeError, KeyError, IndexError):
                        continue
        closes = price_series(bundle)
    sessions = sorted(closes)
    index_code = INDEX[bundle["ticker"]]
    result = {"basis": "未复权场内收盘价与跟踪价格指数；跨拆分不计算端点收益", "coverage": {},
              "price_dates": sessions, "coverage_notes": []}
    if sessions:
        lo, hi = min(sessions, key=closes.get), max(sessions, key=closes.get)
        result["price"] = {"first": sessions[0], "last": sessions[-1], "lowest": [lo, closes[lo]],
                           "highest": [hi, closes[hi]]}
        result["turnover_yi_cny"] = {r["date"]: round(float(r["amount_cny"]) / 100_000_000, 2)
                                     for r in bundle["prices"] if r.get("amount_cny") not in (None, "")}
    breaks = price_breaks(closes, bundle)
    if sessions and not breaks:
        result["price"]["return_pct"] = pct(closes[sessions[0]], closes[sessions[-1]])
    result["price_basis_breaks"] = breaks
    result["coverage"]["prices"] = {"latest": max(sessions, default=None)}
    broad_dates = {r["date"] for p in ("tencent", "eastmoney")
                   for r in bundle.get("online", {}).get(p + "/sh000300", [])}
    result["coverage"]["broad_market"] = {"latest": max(broad_dates, default=None)}
    if sessions and sessions[-1] not in broad_dates:
        result["coverage_notes"].append("沪深300未覆盖期末，大盘归因受限")
    result["coverage"]["financials"] = {"latest": max((r["published_date"] for r in bundle["financials"]), default=None)}
    newest = max((datetime.fromisoformat(n["published"]) for n in bundle["news"]), default=None)
    result["coverage"]["news"] = {"latest": newest.isoformat() if newest else None}
    for section in ("tracking_index", "nav"):
        rows = {r["date"]: r for r in bundle[section]}
        expected = [d for d in sessions if section == "tracking_index" or d < day]
        missing = sorted(set(expected) - rows.keys())
        if allow_fill and missing:
            try:
                if section == "tracking_index":
                    extra = tracking_history(index_code, missing[0], missing[-1])
                else:
                    extra = nav_history(bundle["ticker"], missing[0], day, closes)
                for r in extra:
                    rows.setdefault(r["date"], r)
                bundle[section] = [rows[d] for d in sorted(rows)]
                bundle.setdefault("supplements", []).append({"series": section, "requested": missing,
                    "added": [d for d in missing if d in rows]})
            except (OSError, ValueError, TypeError, KeyError) as exc:
                result["coverage_notes"].append(f"{section} 补查失败（{type(exc).__name__}）")
        missing = sorted(set(expected) - rows.keys())
        result["coverage"][section] = {"latest": max(rows, default=None), "missing": missing}
        if missing:
            result["coverage_notes"].append(f"{section} 缺 {', '.join(missing)}")
    index = {r["date"]: float(r["close"]) for r in bundle["tracking_index"]}
    result["attribution"] = attribution_facts(bundle)
    common = sorted(closes.keys() & index.keys())
    if len(common) >= 2:
        a, b = common[0], common[-1]
        aligned = {"from": a, "to": b, "observations": len(common)}
        if not any(a < d <= b for d in breaks):
            aligned.update(etf_pct=pct(closes[a], closes[b]), index_pct=pct(index[a], index[b]))
            aligned["excess_pp"] = round(aligned["etf_pct"] - aligned["index_pct"], 5)
        result["matched"] = aligned
    holding = bundle.get("disclosed_holdings") or {}
    stocks = sorted((h for h in holding.get("holdings", []) if h.get("weight_pct") is not None),
                    key=lambda h: float(h["weight_pct"]), reverse=True)
    if stocks:
        result["financial_groups"] = financial_groups(stocks[:10], bundle["financials"])
        result["holdings"] = {"published": holding["published_date"], "largest_stock": stocks[0]["stock"],
                              "largest_weight_pct": float(stocks[0]["weight_pct"]),
                              "top10_weight_pct": round(sum(float(x["weight_pct"]) for x in stocks[:10]), 4),
                              "count": len(stocks[:10])}
    return result


def price_breaks(closes, bundle):
    reported = {r["date"]: r.get("return_pct") for r in bundle["prices"]}
    days = sorted(closes)
    breaks = []
    for a, b in zip(days, days[1:]):
        move = pct(closes[a], closes[b])
        official = reported.get(b)
        if abs(move) > 30 or (official not in ("", None) and math.isfinite(float(official))
                              and abs(move - float(official)) > 1):
            breaks.append(b)
    return breaks


def lookup(bundle, topic, query):
    if topic == "market":
        match = re.search(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)", query)
        if any(word in query.casefold() for word in ("份额", "规模", "费率", "管理费", "托管费", "申购", "赎回",
                "申赎", "拆分", "季报", "产品资料", "资产净值", "share", "fee")):
            target = date.fromisoformat(match.group()).isoformat() if match else bundle["as_of"][:10]
            if target > bundle["as_of"][:10]:
                return {"gap": "日期超过分析截止日"}
            periods = bundle.get("fund_products", [])
            daily = bundle.get("online", {}).get("tushare/fund_share", [])
            period_query = match and ("报告期" in query or "季报" in query)
            if period_query:
                periods = [r for r in periods if r["period_end"] == target]
                daily = []
            else:
                periods = [r for r in periods if r["published_date"] < target]
                if match:
                    daily = [r for r in daily if str(r["trade_date"]).replace("-", "") == target.replace("-", "")]
            result = {"quarterly_product": periods[-1] if periods else None, "fund_share": daily,
                      "coverage": "季报金额为元、份额为份。total_share_change 是全季总份额变化，split_change 仅为拆分调整；net_subscriptions 为全季申购减赎回。每日份额仅列实际取得的记录；每日净申购、费率及申赎状态缺证据时留空。"}
            if (bundle.get("online_enabled") and not period_query and
                    any(word in query for word in ("份额","申购","赎回","申赎"))):
                from quantumn.data.etf_sessions import CALENDAR
                from quantumn.data.fund_capital import daily_shares
                dates = [d for d in CALENDAR.read_text().split()
                         if bundle["start"] <= d < bundle["as_of"][:10] and (not match or d == target)]
                try:
                    rows, failures = daily_shares(CALENDAR.parents[1],"SH"+bundle["ticker"],dates)
                    result.update(exchange_shares=rows,missing_share_dates=sorted(set(dates)-{r["date"] for r in rows}),
                                  share_errors=failures)
                except (OSError,ValueError) as exc:
                    result["share_error"] = type(exc).__name__
                result["coverage"] += " exchange_shares 为上交所历史日终份额，单位为份，限截止日之前；取得时间另列，非盘中实时数据。"
            wants_quote = any(word in query for word in ("行情", "收盘", "成交", "指数", "净值"))
            if not match or period_query or target < bundle["start"] or not wants_quote:
                return result
        else:
            result = {}
        if match:
            target = date.fromisoformat(match.group()).isoformat()
            if not bundle["start"] <= target <= bundle["as_of"][:10]:
                return {"gap": "日期超出研究窗口"}
            closes = price_series(bundle)
            index = next((r for r in bundle["tracking_index"] if r["date"] == target), None)
            prices = [r for r in bundle["prices"] if r["date"] == target]
            if bundle.get("online_enabled"):
                if not index:
                    index = next(iter(tracking_history(INDEX[bundle["ticker"]], target, target)), None)
                if target not in closes:
                    prices = market_history("sh" + bundle["ticker"], target, target, "eastmoney")
                    closes.update({r["date"]: float(r["close"]) for r in prices})
            return {**result, "date": target, "etf_close": closes.get(target), "market_rows": prices, "index_row": index}
        return bundle["verified_facts"]
    if topic == "filing" and query == "":
        holding = bundle.get("disclosed_holdings") or {}
        latest = {r["code"]: r for r in bundle.get("financials", [])}
        holdings = []
        for h in holding.get("holdings", []):
            report = latest.get(h["stock"], {})
            holdings.append(dict(code=h["stock"], name=h.get("name"), weight_pct=h.get("weight_pct"),
                period_end=report.get("period_end"), published_date=report.get("published_date"),
                report_url=report.get("report_url")))
        return dict(holdings_published=holding.get("published_date"), holdings_url=holding.get("report_url"),
                    holdings=holdings, reports_available=sum(r["report_url"] is not None for r in holdings),
                    detail="按所列持仓代码调用 lookup_filing 查看报表数据及页码")
    if topic == "news" and isinstance(query, str) and not query.strip():
        events = bundle.get("attribution_events", [])
        candidates = sorted(bundle.get("news", []), key=lambda row: datetime.fromisoformat(row["published"]),
                            reverse=True)
        return dict(events=events, candidates=candidates, matched=len(events) + len(candidates),
                    status="found" if events or candidates else "no_match",
                    window=[bundle["start"], bundle["as_of"][:10]])
    if not isinstance(query, str) or not query.strip():
        return {"gap": "请提供公司代码或事件关键词"}
    term = query.strip().casefold()
    if topic == "filing":
        return [r for r in bundle["financials"] if r["code"] in term]
    if topic == "news":
        events = [e for e in bundle.get("attribution_events", []) if any(
            w in " ".join((e["category"], e["title"], e["detail"], e["family"])).casefold() for w in term.split())]
        if events:
            return {"events": events, "candidates": [n for n in bundle["news"] if any(
                w in n["title"].casefold() for w in term.split())][:12]}
        words = term.split()
        def score(n):
            text = (n["title"] + n.get("excerpt", "")).casefold()
            return sum(w in text for w in words)
        matches = sorted((n for n in bundle["news"] if score(n)), key=lambda n: (score(n), n["published"]), reverse=True)
        holding = (bundle.get("disclosed_holdings") or {}).get("holdings", [])
        stocks = [h for h in holding if term in (h["stock"], h.get("name", "").casefold())]
        if stocks and bundle.get("online_enabled") and not matches:
            from quantumn.data.etf_research_feeds import supplement
            extra = dict(bundle, disclosed_holdings={"holdings": stocks}, news=[], gaps=[])
            supplement(extra, ["eastmoney"])
            return {"candidate_news": extra["news"][:12], "gaps": extra["gaps"]}
        return {"candidates": matches[:12], "query": query, "matched": len(matches)}
    return {"gap": "未知查询"}
