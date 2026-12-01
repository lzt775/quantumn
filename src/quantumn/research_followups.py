"""Choose an unvisited, evidence-backed follow-up when a research role stops early."""
import json
import re
from datetime import date, timedelta


def request_key(request, fund=None):
    args = dict(request.get("arguments", {k:v for k,v in request.items() if k != "tool"}))
    if fund and request["tool"] in ("lookup_filing","lookup_news","get_research_feed"):
        args.setdefault("fund", fund)
    if request["tool"] in ("stock_news","stock_disclosures"):
        code = str(args.get("symbol","")).upper()
        args["symbol"] = code[2:] if code[:2] in ("SH","SZ","BJ") else code
        if args.get("event_day"):
            try:
                day = date.fromisoformat(args["event_day"])
            except (TypeError,ValueError):
                pass
            else:
                args.setdefault("start", (day - timedelta(days=14)).isoformat())
                args.setdefault("end", day.isoformat())
    return json.dumps([request["tool"], args], ensure_ascii=False, sort_keys=True)


def _news_scope(request, fund=None):
    args = request.get("arguments", request)
    return args.get("ticker"), args.get("curr_date"), args.get("fund") or request.get("fund") or fund or args.get("ticker")


def evidence_link(entries, request):
    """Link matching returned identifiers without attributing a motive to the model."""
    args = request.get("arguments", request)
    if request["tool"] == "get_stock_news_details_unified":
        ids = {v.strip() for v in str(args.get("news_ids", "")).split(",") if v.strip()}
        for entry in reversed(entries):
            parent = entry["request"]
            if parent["tool"] != "get_stock_news_headlines_unified":
                continue
            if _news_scope(parent) == _news_scope(request):
                result = entry["result"]
                titles = result.get("result", result) if isinstance(result, dict) else result
                if isinstance(titles, str) and ids and all(f"[news_id: {key}]" in titles for key in ids):
                    return dict(parent=parent, reason="按同一标的和日期的标题编号核对明细")
    day = args.get("event_day")
    if not day:
        return None
    symbol = str(args.get("symbol") or args.get("query") or "").upper()
    if symbol[:2] in ("SH","SZ","BJ"):
        symbol = symbol[2:]
    for entry in reversed(entries):
        parent, result = entry["request"], entry["result"]
        if not isinstance(result,dict):
            continue
        if (symbol and parent["tool"] == "lookup_filing" and result.get("event_day") == day
                and isinstance(result.get("result"),dict)
                and any(h["code"] == symbol for h in result["result"].get("holdings", []))):
            return dict(parent=parent, reason=f"{day} 的已披露持仓包含 {symbol}")
        if parent["tool"] == "auction_segments" and day in (result.get("summary") or {}).get("matched_examples", {}):
            return dict(parent=parent, reason=f"{day} 出现在分段收益对照样本中")
    return None


def evidence_brief(result):
    """Keep coverage and provenance visible even when role or RD context is shortened."""
    if not isinstance(result, dict):
        return {"excerpt": str(result)[:180]}
    data = result.get("result", result)
    brief = {k:result[k] for k in ("status","source","window","source_window","event_day","cutoff","access","gap","error","detail")
             if k in result}
    if isinstance(data, dict):
        for key in ("gap","source","matched","available_sessions","latest_date","reports_available","holdings_published"):
            if key in data:
                brief[key] = data[key]
        for key in ("rows","items","events","candidates","holdings","daily","indexes","reports"):
            if isinstance(data.get(key), (list,dict)):
                brief[key + "_count"] = len(data[key])
        if isinstance(data.get("summary"),dict):
            brief.update({k:data["summary"][k] for k in ("window","aligned","high_opens") if k in data["summary"]})
    elif isinstance(data,list):
        brief["count"] = len(data)
    else:
        brief["excerpt"] = str(data)[:180]
    return brief


def event_receipts(entries):
    receipts = {}
    for entry in entries:
        req, result = entry["request"], entry["result"]
        args = req.get("arguments", req)
        if not isinstance(result, dict):
            continue
        day = args.get("event_day") or result.get("event_day")
        if not day:
            continue
        info = evidence_brief(result)
        receipts.setdefault(day, []).append(dict(tool=req["tool"], symbol=args.get("symbol") or args.get("query"),
            **{k:info[k] for k in ("matched","holdings_count","count","events_count","source","status","gap") if k in info}))
    return receipts


def contradicted_lookups(report, receipts):
    """Check explicit dated denials of a completed lookup, independent of event relevance."""
    issues = []
    for clause in re.split(r"[。；;！？\n]", report):
        if not re.search(r"未查(?:询)?(?:[，,、。；\s]|$)|没有查询|未曾查询|尚未查询", clause):
            continue
        if re.search(r"其余|其他|全部|逐一|未查全", clause):
            continue
        for day, rows in receipts.items():
            if day not in clause:
                continue
            codes = set(re.findall(r"(?<!\d)\d{6}(?!\d)", clause))
            matched = [r for r in rows if (not codes or any(c in str(r["symbol"]) for c in codes))
                       and ((r["tool"] == "stock_disclosures" and r.get("matched") and "公告" in clause and
                             (codes or ("基金公告" in clause and "基金" in r.get("source",""))
                              or (re.search(r"个股公告|公司公告|持仓公告",clause) and "公司" in r.get("source",""))))
                            or (r["tool"] == "lookup_filing" and "持仓" in clause and r.get("holdings_count")))]
            if matched:
                issues.append(f"{day} 实际查询记录 " + json.dumps(matched,ensure_ascii=False))
    return issues


def next_lead(entries, available, fund, role):
    seen = {request_key(e["request"], fund) for e in entries}
    if role == "news_analyst_v2" and "get_stock_news_details_unified" in available:
        # Use the original news tool's recommendations from this frozen headline
        # receipt. Re-fetching a live candidate list could change the IDs.
        opened = set()
        for entry in entries:
            req = entry["request"]
            if req["tool"] == "get_stock_news_details_unified":
                opened.add(_news_scope(req, fund))
        for entry in reversed(entries):
            parent = entry["request"]
            if parent["tool"] != "get_stock_news_headlines_unified":
                continue
            args = parent.get("arguments", parent)
            scope = _news_scope(parent, fund)
            if not all(scope) or scope in opened:
                continue
            result = entry["result"]
            titles = result.get("result", result) if isinstance(result, dict) else result
            if not isinstance(titles, str):
                continue
            parts = re.split(r"(?m)^- \[news_id: ([\w-]+)\]", titles)
            rows = list(zip(parts[1::2], parts[2::2]))
            ids = list(dict.fromkeys(key for action in ("建议查看", "按需查看") for key, body in rows
                                     if f"明细建议: {action}" in body))
            if ids:
                params = {k: args[k] for k in ("ticker", "curr_date", "fund") if k in args}
                if parent.get("fund"):
                    params["fund"] = parent["fund"]
                params["news_ids"] = ",".join(ids[:3])
                return dict(request=dict(tool="get_stock_news_details_unified", arguments=params),
                            parent=parent, reason="核对标题工具建议展开的新闻明细")
    matched_days = any(e["request"]["tool"] == "auction_segments" and isinstance(e["result"],dict)
                       and (e["result"].get("summary") or {}).get("matched_examples")
                       for e in entries)
    for entry in reversed(entries):
        parent, result = entry["request"], entry["result"]
        if not isinstance(result, dict):
            continue
        name = parent["tool"]
        args = parent.get("arguments", {k:v for k,v in parent.items() if k != "tool"})
        day = args.get("event_day")
        data = result.get("result", result)
        candidates = []
        if fund and name == "archived_reports" and not result.get("reports"):
            candidates.extend([("auction_segments", {}, "没有同期日报，直接核对训练样本与反例"),
                               ("lookup_filing", {"fund":fund, "query":""}, "从已披露的基金持仓重建证据")])
        if fund and name == "training_bars" and isinstance(args.get("fields"),list) and any(
                f in ("gap","$gap") for f in args["fields"]):
            candidates.append(("auction_segments", {}, "核对高开样本、时段标签与走势相反的反例"))
        if fund and name == "get_stock_news_headlines_unified" and isinstance(data,str) and "未获取到可用新闻标题" in data:
            candidates.append(("stock_disclosures", {"symbol":fund}, "标题渠道为空，改查基金公告索引"))
        if fund and name == "lookup_news" and isinstance(data, dict) and not any(
                data.get(key) for key in ("events", "candidates", "candidate_news")):
            candidates.append(("stock_disclosures", dict(symbol=fund, **({"event_day":day} if day else {})),
                               "归档关键词没有命中，核对基金公开公告"))
        if fund and name == "get_sector_daily_tool" and isinstance(data, dict) and data.get("gap"):
            candidates.append(("get_research_feed", {"fund":fund,"feed":"funddata"},
                               "行业序列缺失，补查跟踪指数作独立对照，保留行业缺口"))
        if name == "stock_news" and (result.get("gap") or result.get("status") == "failed"):
            params = {k:args[k] for k in ("symbol","start","end","event_day") if k in args}
            if "symbol" in params:
                candidates.append(("stock_disclosures", params, "新闻未取得窗口内证据，转查同一证券同期公告"))
        if name == "stock_disclosures" and result.get("gap") and args.get("symbol") and args.get("symbol") != fund:
            candidates.append(("stock_news", args, "公司公告缺少匹配，核对同期个股资讯及渠道覆盖期"))
        if name == "lookup_filing" and (args.get("fund") or fund) and (day or not matched_days) and not args.get("query") and isinstance(data, dict):
            holdings = data.get("holdings", [])
            priced = [h for h in holdings if h.get("opening_gap_pct") is not None and h.get("weight_pct")]
            if priced:
                target = max(priced, key=lambda h:abs(h["opening_gap_pct"]) * float(h["weight_pct"]))
                reason = "按已披露权重乘开盘缺口绝对值，追查影响较大的持仓"
            elif holdings and not day:
                target = max(holdings, key=lambda h:(h.get("published_date") or "", float(h.get("weight_pct") or 0)))
                reason = "根据报告披露日期和持仓权重选择公司，核对最新变化"
            elif holdings:
                target = max(holdings, key=lambda h:float(h.get("weight_pct") or 0))
                reason = "持仓缺开盘行情，按已公开权重追查公司证据"
            else:
                target = None
                if day:
                    candidates.append(("lookup_news", dict(fund=args.get("fund",fund), event_day=day, query="FOMC CPI 产业政策"),
                                       "当时缺少已披露的持仓样本，改查竞价前的宏观与产业事件"))
            if target:
                symbol = target["code"]
                when = {"event_day":day} if day else {}
                if role == "financials":
                    candidates.append(("lookup_filing", dict(fund=args.get("fund", fund), query=symbol, **when), reason+"；读取报表"))
                candidates.append(("stock_disclosures", dict(symbol=symbol, **when), reason+"；核对公告"))
        if name == "auction_segments" and fund:
            dates = result.get("summary", {}).get("matched_examples", {})
            for event_day in dates:
                candidates.append(("lookup_filing", dict(fund=fund, query="", event_day=event_day),
                                   "对照开盘相近、后续表现相反的样本，核对该日竞价时已公开的持仓"))
        for tool, params, reason in candidates:
            request = dict(tool=tool, arguments=params)
            if tool in available and request_key(request, fund) not in seen:
                return dict(request=request, parent=parent, reason=reason)
    return None
