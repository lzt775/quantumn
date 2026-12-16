"""Choose an unvisited, evidence-backed follow-up when a research role stops early."""
import json
import re
from datetime import date, timedelta
from decimal import Decimal


PRIOR_BAR_FIELDS = frozenset(("$open", "$high", "$low", "$close", "$volume", "$amount", "$factor"))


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
    if request["tool"] in ("market_page","market_original") and args.get("receipt"):
        for entry in reversed(entries):
            packet = entry.get("result")
            if isinstance(packet,dict) and entry["request"]["tool"] in ("stock_news","stock_disclosures","market_query") and packet.get("receipt")==args["receipt"]:
                return dict(parent=entry["request"],reason="沿用同一公共数据回执核对明细或原文")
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


def dated_series(result):
    """Named date-indexed tables actually present in a tool receipt."""
    data = result.get("result", result)
    if not isinstance(data, dict):
        return {}
    tables = {}
    rows = data.get("rows")
    if isinstance(rows, dict):
        tables["rows"] = [dict(row, date=day) for day, row in rows.items() if isinstance(row, dict)]
    elif isinstance(rows,list) and data.get("kind")=="market_query":
        tables["rows"] = rows
    elif isinstance(data.get("daily"), list):
        tables["rows"] = data["daily"]
    if data.get("feed") in ("funddata", "tencent") and isinstance(data.get("data"), dict):
        tables.update((name, rows) for name, rows in data["data"].items() if isinstance(rows, list))
    for index in data.get("indexes") or []:
        if isinstance(index, dict) and index.get("symbol") and isinstance(index.get("daily"), list):
            tables[index["symbol"]] = index["daily"]
    return {name: sorted((row for row in rows if isinstance(row, dict) and
                          isinstance(row.get("date"), str)), key=lambda row: row["date"])
            for name, rows in tables.items()}


def prior_session_coverage(rows, previous):
    by_field = {}
    for row in rows:
        source_day = previous.get(row["date"])
        if source_day:
            for field in PRIOR_BAR_FIELDS.intersection(row):
                if row[field] is not None:
                    by_field.setdefault(field, set()).add(source_day)
    return {field: dict(window=[min(days), max(days)], rows_count=len(days)) for field, days in sorted(by_field.items())}


def evidence_brief(result):
    """Keep coverage and provenance visible even when role or RD context is shortened."""
    if not isinstance(result, dict):
        return {"excerpt": str(result)[:180]}
    data = result.get("result", result)
    brief = {k:result[k] for k in ("status","source","window","source_window","event_day","cutoff","access","gap","error","detail","receipt","dataset_title","derived_from")
             if k in result}
    if isinstance(data, dict):
        for key in ("gap","error","source","matched","available_sessions","returned_sessions","truncated",
                    "requested_window","latest_date","reports_available","holdings_published"):
            if key in data:
                brief[key] = data[key]
        for key in ("rows","items","events","candidates","holdings","daily","indexes","reports"):
            if isinstance(data.get(key), (list,dict)):
                brief[key + "_count"] = len(data[key])
        if isinstance(data.get("summary"),dict):
            brief.update({k:data["summary"][k] for k in ("window","aligned","high_opens") if k in data["summary"]})
        if isinstance(data.get("quarterly_product"), dict):
            product = data["quarterly_product"]
            brief["quarterly_product"] = {k: product[k] for k in ("period_end", "published_date", "assets_cny")
                                          if product.get(k) is not None}
        series = {}
        for name, rows in dated_series(result).items():
            columns = {}
            for row in rows:
                for field, value in row.items():
                    if field not in ("date", "source", "source_url", "indexCode", "obtained_at") and value is not None:
                        columns[field] = columns.get(field, 0) + 1
            series[name] = dict(window=[rows[0]["date"], rows[-1]["date"]] if rows else [],
                                rows_count=len(rows), values_by_field=columns)
            if name == "rows" and data.get("feature_timing") and data.get("previous_sessions"):
                coverage = prior_session_coverage(rows, data["previous_sessions"])
                if coverage:
                    series[name]["prior_session_fields"] = coverage
                    common = next(iter(coverage.values()))
                    if all(c == common for c in coverage.values()):
                        series[name]["prior_session_window"] = common["window"]
                        series[name]["prior_session_rows"] = common["rows_count"]
        if series:
            brief["series"] = series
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


def price_source_dates(bars, entries):
    if "previous_sessions" in bars:
        return bars["previous_sessions"]
    # Older bars omit dates. A complete auction receipt records its calendar as
    # the union of all aligned and missing sessions, even when labels are sparse.
    previous = {}
    for entry in entries:
        archive = entry["result"]
        if entry["request"]["tool"] != "auction_segments" or archive.get("symbol") != bars.get("symbol"):
            continue
        summary = archive.get("summary", {})
        days = sorted(set(archive.get("rows", {})).union(summary.get("missing", ())))
        if len(days) == summary.get("expected"):
            previous.update(zip(days[1:],days))
    return previous


def dated_closes(snapshot):
    return sorted(re.findall(r"(?m)^- (\d{4}-\d{2}-\d{2}):\s*收盘\s+(\d+(?:\.\d+)?)", snapshot))


def same_day_product_quotes(entries):
    """Match only dated exchange closes to NAV by fund and date, retaining both receipts."""
    closes, navs = {}, {}
    items = entries.items() if isinstance(entries, dict) else ((e.get("evidence_id") or e.get("id"),e) for e in entries)
    for ref, entry in items:
        envelope = entry["result"]
        if not isinstance(envelope, dict) or not (fund := envelope.get("fund")):
            continue
        data = envelope.get("result")
        tool = entry["request"]["tool"]
        if tool == "get_etf_fundamentals" and isinstance(data,str):
            for day, value in dated_closes(data):
                closes.setdefault(fund,{})[day] = dict(date=day,close=float(value),evidence_id=ref)
        if tool == "get_research_feed" and isinstance(data,dict) and data.get("feed") == "funddata":
            for row in data.get("data",{}).get("eastmoney/nav/"+fund,[]):
                if row.get("date") and row.get("unit_nav") is not None:
                    navs.setdefault(fund,{})[row["date"]] = dict(date=row["date"],unit_nav=row["unit_nav"],
                                                                 premium_pct=row.get("premium_pct"),evidence_id=ref)
    result = {}
    for fund in closes.keys() | navs.keys():
        prices, net = closes.get(fund,{}), navs.get(fund,{})
        item = result[fund] = {}
        if prices:
            item["latest_close"] = prices[max(prices)]
        if net:
            item["latest_nav"] = net[max(net)]
        if common := prices.keys() & net.keys():
            day = max(common)
            item["latest_same_day"] = dict(date=day, close=prices[day]["close"], unit_nav=net[day]["unit_nav"],
                premium_pct=net[day]["premium_pct"], close_evidence_id=prices[day]["evidence_id"],
                nav_evidence_id=net[day]["evidence_id"])
    return result


def snapshot_date_conflicts(report, entries):
    """Check cross-source comparisons where both numbers and observation dates can be recovered."""
    # Quoting a rejected observation is normal in a revision. Strip only the
    # quoted error and its explicit retraction; keep any new assertion after it.
    report = re.sub(
        r'(?:原稿|旧稿|前稿|原文)(?:中(?:的)?)?\s*[“「『"]'
        r'[^”」』"\n]*[”」』"]\s*(?:基于错日配对[，,]\s*)?'
        r'(?:应作废|作废|应撤回|撤回|须更正|有误)',
        "", report,
    )
    issues = []
    bar_receipts = [e for e in entries if e["request"]["tool"] == "training_bars" and isinstance(e.get("result"), dict)]
    symbols = {e["result"].get("symbol") for e in bar_receipts}
    for claim in re.split(r"[。！？；;\n]", report):
        if not re.search(r"成交额|\$amount", claim) or re.search(r"节选|部分区间|子区间|举例|若按", claim):
            continue
        period = re.search(r"(?:实际(?:场内|观测|交易|来源)日?|来源日|源交易日)\s*(?:区间|范围|期间|覆盖)\s*(?:为|是|从|[:：])?\s*"
                           r"(\d{4}-\d{2}-\d{2})\s*(?:至|到|[—–~～])\s*(\d{4}-\d{2}-\d{2})", claim)
        if not period:
            continue
        for entry in bar_receipts:
            bars = entry["result"]
            cited = re.findall(r"E-[0-9a-f]+", claim, re.I)
            if cited and entry.get("evidence_id") not in cited:
                continue
            if not cited and (not entry["request"].get("arguments", {}).get("full_window") or
                              (len(symbols) > 1 and str(bars.get("symbol", ""))[-6:] not in claim)):
                continue
            coverage = evidence_brief(bars).get("series", {}).get("rows", {})
            amount = coverage.get("prior_session_fields", {}).get("$amount")
            if not amount or amount["rows_count"] != coverage["values_by_field"]["$amount"]:
                continue
            expected = amount["window"]
            stated = list(period.groups())
            if stated != expected and any(stated[i] == coverage["window"][i] != expected[i] for i in (0, 1)):
                issues.append(f"$amount 的决策日区间为 {' 至 '.join(coverage['window'])}，成交额实际观测日为 "
                              f"{' 至 '.join(expected)}，共 {amount['rows_count']} 个日值。")
    for entry in entries:
        if entry["request"]["tool"] != "get_etf_fundamentals":
            continue
        envelope = entry.get("result") or {}
        raw = envelope.get("result") if isinstance(envelope, dict) else None
        if not isinstance(raw, str):
            continue
        nav = re.search(r"(?m)^- 单位净值:\s*(\d+(?:\.\d+)?)", raw)
        nav_day = re.search(r"(?m)^- 净值日期:\s*(\d{4}-\d{2}-\d{2})",raw)
        closes = dated_closes(raw)
        if not closes:
            continue
        close_day, close = closes[-1]
        quote_pattern = (r"(?<![\d/-])(?:(\d{4})[-/年])?(\d{1,2})[-/月](\d{1,2})日?\s*(?:当日|的)?\s*"
                         r"(?:ETF\s*)?(?:场内市价|场内收盘价?|收盘市价|收盘价?)\s*(?:为|是|报|约为|约|[:：=])?\s*(\d+(?:\.\d+)?)")
        for claim in re.split(r"[。！？；;\n]",report):
            if re.search(r"跟踪指数|基准指数|成分股|假设|举例|并非|不是|09[:：]35|盘中", claim):
                continue
            symbols = re.findall(r"(?<![\da-zA-Z])(?:SH|SZ)?(\d{6})(?![\da-zA-Z])", claim)
            if symbols and set(symbols) != {str(envelope.get("fund",""))}:
                continue
            for year, month, day, price in re.findall(quote_pattern,claim):
                suffix = f"-{int(month):02d}-{int(day):02d}"
                matches = [(d,p) for d,p in closes if d.endswith(suffix) and (not year or d[:4] == year)]
                if len(matches) == 1:
                    actual_day, actual_price = matches[0]
                    stated = Decimal(price)
                    if abs(stated - Decimal(actual_price)) > Decimal(5).scaleb(stated.as_tuple().exponent-1):
                        issues.append(f"{actual_day} 的 ETF 场内收盘为 {actual_price}，原文写为 {price}，请对照近期走势的日期。")
        spot_amount = re.search(r"(?m)^- 成交额:\s*(\d+(?:\.\d+)?)",raw)
        if spot_amount and close_day == str(envelope.get("as_of",""))[:10]:
            for bar in entries:
                result = bar["result"]
                if (bar["request"]["tool"] != "training_bars" or not result.get("feature_timing")
                        or str(result.get("symbol",""))[-6:] != envelope.get("fund")):
                    continue
                amount = result.get("rows",{}).get(close_day,{}).get("$amount")
                source_day = price_source_dates(result,entries).get(close_day)
                if amount is None or not source_day or source_day == close_day:
                    continue
                for claim in re.split(r"[。！？；;\n]", report):
                    if "同日" not in claim or "成交额" not in claim or re.search(
                        r"非同日|非同一天|不同日|并非|不是|不能|不宜|未必|跨日|错位", claim
                    ):
                        continue
                    figures = {Decimal(x) for x in re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)(?![\d.])",claim.replace(",",""))}
                    if {Decimal(spot_amount[1]), Decimal(str(amount))} <= figures:
                        issues.append(f"{close_day} 快照成交额与竞价特征 $amount 对应不同交易日，"
                                      f"该行 $amount 的实际观测日为 {source_day}。请按交易日对齐。")
        if not nav or not nav_day:
            continue
        if close_day == nav_day[1] or Decimal(nav[1]) == 0:
            continue
        cross_date_pct = (Decimal(close) / Decimal(nav[1]) - 1) * 100
        for claim in re.split(r"[。；;！？\n]", report):
            if not all(re.search(r"(?<!\d)" + re.escape(v) + r"(?!\d)", claim) for v in (close, nav[1])):
                continue
            if re.search(r"错配|跨日|不可比|异日|不能(?:据此|用来)?(?:计算|视为)|不宜计算|仅作示例", claim):
                continue
            pct = re.search(r"(?:场内价对净值|折溢价(?:率)?|溢价(?:率)?|折价(?:率)?)\s*(?:约为|约|为|是|[:：=])?"
                            r"\s*([+＋\-−]?\d+(?:\.\d+)?)\s*[%％]",claim)
            if pct:
                stated = Decimal(pct[1].translate(str.maketrans("＋−","+-")))
                tolerance = Decimal(5).scaleb(stated.as_tuple().exponent-1)
                if abs(abs(stated)-abs(cross_date_pct)) <= tolerance:
                    issues.append(f"{close_day} 场内收盘价 {close} 与 {nav_day[1]} 单位净值 {nav[1]} 不同日；"
                                  "请引用同日折溢价字段或说明当日折溢价无法确认。")
    return issues


def contradicted_series_claims(report, entries):
    """Flag an explicit denial of a daily series only when the named column exists.

    Sparse coverage can refute a blanket 'only a snapshot', but cannot prove a whole
    training window, an as-traded observation, a derived indicator or a joined panel.
    """
    columns = (
        ("auction_segments", r"(?:约?09[:：]35\s*(?:的)?\s*(?:执行|成交|参考)价|分日执行价)", "entry"),
        ("get_research_feed", r"单位净值|\bNAV\b", "unit_nav"),
        ("get_research_feed", r"折溢价率?", "premium_pct"),
        ("training_bars", r"成交额", "$amount"),
    )
    if isinstance(entries, dict):
        entries = [dict(r, evidence_id=key) for key, r in entries.items()]
    else:
        entries = list(entries)
    issues = snapshot_date_conflicts(report, entries)
    for sentence in re.split(r"[。！？；;\n，]", report):
        cited = set(re.findall(r"\bE-[a-f\d]+", sentence, flags=re.I))
        sentence = re.sub(r"\[?E-[a-f\d]+(?::\w+)?\]?", "", sentence, flags=re.I)
        if not re.search(r"逐日|分日|序列|日成交额|快照", sentence):
            continue
        if not re.search(r"不存在|仅(?:有|为)?(?:单日|一天|快照)|只(?:有|提供)(?:单日|一天|快照)|"
                         r"(?:没有|无|缺少|未提供|无法取到|未获取到).{0,10}(?:逐日|分日)", sentence):
            continue
        if re.search(r"齐全|完整|全(?:部|期|窗口|训练期)|覆盖|配对|对齐|四列|同时|分档|分组|"
                     r"竞价前|当时实取|当日可知|指数|个股|若|如果|是否|能否|[0-9]{4}[-年]|"
                     r"(?:[两三这]个?|该|此|上述)(?:序列|表|文件|渠道|字段)", sentence):
            continue
        for tool, pattern, field in columns:
            if not re.search(pattern, sentence, re.I):
                continue
            # Leave mixed lists to the author's coverage statement: a missing
            # second column (e.g. shares) may be essential to the claim.
            if re.search(r"份额|管理费|申赎|均线|滑点|复权|分钟级|分笔|当日成交额|\$auctionopen", sentence):
                continue
            for entry in entries:
                if entry["request"]["tool"] != tool or not isinstance(entry.get("result"), dict):
                    continue
                result = entry["result"]
                ref = entry.get("evidence_id") or entry.get("id")
                if cited and ref not in cited:
                    continue
                symbol = str(result.get("symbol") or result.get("fund") or "")[-6:]
                mentioned = set(re.findall(r"(?<![0-9])(?:SH|SZ)?([0-9]{6})(?![0-9a-z])", sentence, re.I))
                if mentioned and mentioned != {symbol}:
                    continue
                for series, rows in dated_series(result).items():
                    dates = [r["date"] for r in rows if r.get(field) is not None]
                    if len(set(dates)) > 1:
                        issues.append(f"{tool} 已有 {dates[0]} 至 {dates[-1]} 的 {field} 共 {len(set(dates))} 日。"
                                      + (f"可用 read_evidence(evidence_id={ref}, series={series}) 查看。" if ref else "请按实际覆盖说明限制。"))
                        break
                else:
                    continue
                break
    return list(dict.fromkeys(issues))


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
        if name == "market_query" and not day:
            if role and entry.get("roles") and role not in entry["roles"]:
                continue
            for hint in result.get("followups", []):
                if role=="sector" and hint["tool"] not in ("industry","business","counterparties"):
                    continue
                if role in ("financials","fundamentals_analyst_v2") and hint["tool"] not in ("disclosures","income","balance","cashflow"):
                    continue
                params = dict(dataset=hint["tool"], symbol=hint["symbol"])
                params.update({k:args[k] for k in ("start","end") if args.get(k)})
                candidates.append(("market_query", params, hint["reason"]))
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
