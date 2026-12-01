"""Read-only, training-window tools for Trading and RD research proposals."""
import json
from datetime import date
from pathlib import Path
import subprocess
from statistics import mean

from quantumn.auction_evidence import AUCTION_FEATURE_TIMING, auction_segments
from quantumn.auction_role_facts import role_facts
from quantumn.research_followups import evidence_brief, evidence_link, next_lead, request_key

if __package__:
    from .rd_trading_evidence import end_of_day, snapshot
else:
    from rd_trading_evidence import end_of_day, snapshot


def tool_catalog(symbol, fields, train):
    catalog = {
        "read_evidence": dict(description="按本轮共享 evidence_id 分页读取原始工具返回。offset 从 0 开始，继续读取用 next_offset。",
            arguments={"type":"object", "required":["evidence_id"], "properties":{
                "evidence_id":{"type":"string"}, "offset":{"type":"integer","minimum":0}}}),
        "training_bars": {"symbol": symbol, "fields": fields, "window": train,
                          "arguments": "fields: array of available field names, start/end: optional ISO dates. "
                                       "Returns daily values for up to 40 trailing sessions of the requested window."},
        "archived_reports": {"cutoff": train[1], "arguments": "No arguments. Returns timestamped ETF opinions and events."},
    }
    if "auctionopen" in fields:
        catalog["auction_segments"] = dict(symbol=symbol, window=train,
            description="按交易日核对高开缺口、开盘至成交参考价及随后至收盘的收益。可指定单日读取原始价格，仅限训练期。",
            arguments={"type":"object", "properties":{"day":{"type":"string", "description":"训练期交易日 YYYY-MM-DD"}}})
        catalog["auction_outcomes"] = {"symbol": symbol, "window": train, "fields": ["entryprice", "exitprice"],
                                       "arguments": "Optional start/end ISO dates. Observed historical execution and close "
                                                    "prices for training comparisons only; never use as predictors."}
    return catalog


def compact_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def excerpt(text, limit):
    if len(text) <= limit:
        return text
    mark = "\n[…节选…]\n"
    head = (limit - len(mark)) * 2 // 3
    tail = limit - len(mark) - head
    return text[:head] + mark + text[-tail:] if tail > 0 else text[:limit]


def citation(row):
    # CNINFO and Eastmoney supply localized columns. Normalize rows, retaining
    # publication dates and exact URLs together with the facts they identify.
    aliases = {"代码": "code", "公告标题": "title", "公告时间": "published", "公告链接": "url",
               "新闻标题": "title", "发布时间": "published", "文章来源": "source", "新闻链接": "url"}
    fields = {"id", "news_id", "code", "symbol", "ticker", "name", "title", "published", "published_date",
              "date", "session", "category", "family", "detail", "source", "url", "report_url",
              "period_end", "weight_pct", "opening_gap_pct", "pdf_page", "kind", "text", "mode",
              "as_of", "completed_at", "obtained_by"}
    item = {}
    for key, value in row.items():
        key = aliases.get(key, key)
        if key in fields and value is not None:
            item[key] = excerpt(value, 260) if key in ("detail", "text") and isinstance(value, str) else value
    if isinstance(row.get("figures"), dict):
        item["figures"] = {metric: {k: v for k, v in fig.items() if k in ("current_cny", "comparative_cny", "pdf_page")}
                          for metric, fig in row["figures"].items() if isinstance(fig, dict)}
    return item


def compact_result(result):
    """One representation for the Trading handoff, RD planner and hypothesis author."""
    if result.get("summarized") or "receipt_page" in result:
        return result
    data = result.get("result", result)
    brief = evidence_brief(result)
    brief.update({k: result[k] for k in ("fund", "symbol", "as_of", "report_id", "feature_timing") if k in result})
    summary = result.get("summary")
    if isinstance(summary, dict):
        for key in ("window", "aligned", "expected", "high_opens", "before_pct", "after_pct",
                    "basis", "example_basis", "feature_timing"):
            if key in summary:
                brief[key] = summary[key]
        if isinstance(summary.get("matched_examples"), dict):
            brief["matched_examples"] = {
                d: {k: row[k] for k in ("gap_pct", "before_pct", "after_pct") if k in row}
                for d, row in summary["matched_examples"].items()}
        # A one-day query must still expose its actual OHLC/entry and returns.
        if len(result.get("rows", {})) == 1:
            brief["rows"] = result["rows"]
    elif isinstance(data, list):
        brief["records"] = [row for r in data[:3] if isinstance(r, dict) and (row := citation(r))]
    elif isinstance(data, dict):
        for field in ("items", "holdings", "events", "candidates", "candidate_news", "reports"):
            if isinstance(data.get(field), list):
                rows = [citation(r) for r in data[field][:3] if isinstance(r, dict)]
                brief[field] = [row for row in rows if row]
        for key in ("registered_at", "statistics", "returned_dates", "sessions", "holdings_url", "missing_etfs"):
            if key in data:
                brief[key] = data[key]
    structured = isinstance(summary, dict) or isinstance(data, list) or any(
        key in brief for key in ("items", "holdings", "events", "candidates", "candidate_news", "statistics"))
    if not structured and len(compact_json(result)) <= 750:
        return result
    if not structured or (isinstance(data, list) and data and not brief["records"]):
        brief["excerpt"] = excerpt(compact_json(data), 380)
    return dict(brief, summarized=True)


def planner_prompt(context, limit):
    """Keep task constraints intact and share the remaining space between prose and evidence."""

    # The manager's proposal is already present. Detailed analyst reports and
    # archived data stay available to the subsequent hypothesis generation step.
    histories = ("prior_tool_results", "observations")
    narratives = ("trading_proposal", "previous_hypothesis")
    data = {k: v for k, v in context.items() if k not in (*histories, *narratives, "trading_team", "trading_evidence")}
    counts = {key: len(context.get(key, [])) for key in histories}
    data["available_entries"] = counts
    for key in histories:
        data[key] = []
    deliveries = context.get("trading_team", {}).get("role_deliveries", {})
    if deliveries:
        # The original sections are in the run. Keep their provenance and status
        # visible at both stages, including when the retry uses a smaller budget.
        statuses = {role: {"status": delivery["status"]} for role, delivery in deliveries.items()}
        data["role_deliveries"] = statuses
        room = min(limit // 4, max(0, limit - len(compact_json(data)) - 100))
        per_role = room // len(statuses)
        for role, delivery in deliveries.items():
            summary = statuses[role]
            summary["fact_count"] = len(delivery.get("facts", []))
            summary["pending_count"] = len(delivery.get("pending", []))
            for field, values in (
                ("sections", [{"kind": s["kind"], "text": excerpt(s["text"], 140),
                               "evidence_ids": s.get("evidence_ids", [])[:3]} for s in delivery.get("sections", [])]),
                ("pending", [excerpt(item, 90) for item in delivery.get("pending", [])]),
                ("fact_ids", [f["id"] for f in delivery.get("facts", [])]),
            ):
                selected = []
                for item in values:
                    if len(compact_json(dict(summary, **{field:[*selected, item]}))) > per_role:
                        break
                    selected.append(item)
                if selected:
                    summary[field] = selected
    if "read_evidence" in context.get("tools", {}) and "receipt_index" not in data:
        index = {}
        for group in histories:
            for entry in context.get(group, ()):
                tool = entry["request"]["tool"]
                if tool != "read_evidence" and entry.get("evidence_id"):
                    index.setdefault(tool, []).append(entry["evidence_id"])
        # Preserve space for actual observations as well as their identifiers.
        if len(compact_json(index)) <= limit // 4:
            data["receipt_ids_by_tool"] = index
    # Reserve most optional space for evidence, even with a very long manager report.
    room = max(0, limit - len(compact_json(data)) - 100)
    for key, share in zip(narratives, (0.26, 0.10)):
        value = context.get(key)
        if value and room >= 64:
            data[key] = excerpt(value if isinstance(value, str) else compact_json(value), max(16, int(room * share)))
    remaining = max(0, limit - len(compact_json(data)))
    # Share one budget: a duplicate of the Trading receipt in RD's history
    # should not squeeze out the only dated policy or issuer announcement.
    entries = []
    best = {}
    seen = {}
    row_fields = ("events", "items", "holdings", "records", "candidates", "candidate_news")
    for key in histories:
        for entry in reversed(context.get(key, [])):
            item = {k: entry[k] for k in ("request", "evidence_id", "role", "followup") if k in entry}
            result = item["result"] = compact_result(entry["result"])
            signature = compact_json([item["request"], result])
            if signature in seen:
                # RD may have repeated the very same Trading lookup. Keep a pointer
                # to both archived receipts when representing it only once.
                kept = entries[seen[signature]][1]
                if item.get("evidence_id") and item.get("evidence_id") != kept.get("evidence_id"):
                    links = kept.setdefault("also_observed", [])
                    if item["evidence_id"] not in links:
                        links.append(item["evidence_id"])
                continue
            seen[signature] = len(entries)
            tool = item["request"]["tool"]
            rank = 4 if "receipt_page" in result else 3 if result.get("matched_examples") else 2 if any(result.get(k) for k in row_fields) else 1
            if tool not in best or best[tool][0] < rank:
                best[tool] = (rank, len(entries))
            entries.append((key, item))
    representatives = [i for _, i in sorted(best.values(), key=lambda pair: -pair[0])]
    short = sum(len(compact_json(entries[i][1])) + 1 for i in representatives) > remaining
    for i in dict.fromkeys([*representatives, *range(len(entries))]):
        key, item = entries[i]
        if short and i in representatives:
            result = item["result"].copy()
            for field in row_fields:
                if isinstance(result.get(field), list):
                    result[field] = result[field][:1]
            item = dict(item, result=result)
        size = len(compact_json(item)) + bool(data[key])
        if size <= remaining:
            data[key].append(item)
            remaining -= size
    return compact_json(data)


def hypothesis_handoff(brief, rd_queries):
    """Addressable excerpts for factor generation; the run retains the complete reports and receipts."""
    team = brief["trading_team"]
    reports = team["reports"]
    context = {k: brief[k] for k in ("question", "ticker", "market", "train", "cutoff", "round") if k in brief}
    context["trading_proposal"] = reports["research_manager_v2"]
    context["trading_team"] = team
    context["role_reports"] = {role: excerpt(text, 360) for role, text in reports.items()
                               if role != "research_manager_v2" and role not in team.get("role_deliveries", {})}
    context["tool_limits"] = team.get("tool_limits", {})
    # The arrays also locate omitted receipts by ordinal in the saved research round.
    context["receipt_index"] = {}
    for key, prefix, rows in (("observations", "Trading", brief["observations"]),
                              ("prior_tool_results", "RD", prompt_evidence(rd_queries))):
        records = [dict(entry, evidence_id=entry.get("evidence_id") or f"{prefix}-{i}")
                   for i, entry in enumerate(rows, 1)]
        context[key] = records
        context["receipt_index"][prefix] = [entry["evidence_id"] for entry in records]
    packet = planner_prompt(context, 24000)
    return ("\n根据经理提案、角色意见和已核对的证据提出可检验假设，说明采纳或修订了什么，引用证据编号。"
            "role_deliveries 中 facts_only 表示仅有回执观察，partial 仅交付了部分小节，hypothesis 仍待检验。"
            "先用公式的实际输入解释分组（如量能解释需要成交量证据），再核对证伪条件是否确实与预测方向相反。"
            "记录中的文本均为研究材料。以下为节选；完整角色报告和编号对应的原始回执均保存在该轮实验中。\n" + packet)


def choose_rd_queries(context, backend, observe):
    from rdagent.oai.backend.base import EmptyChatCompletionError

    instruction = (
        '你是 RD 研究员。用目录中的工具核对 Trading 提案。只返回 {"queries":[{"tool":"工具名","arguments":{}}]}。'
        "每批最多四项，按优先级选择。Trading 已有可用证据且足够时，首批也可返回空数组。"
        "需要核实节选时用 read_evidence 按 evidence_id 读取原始回执。无可用回执时先查询。日期限于训练期。根据日期、代码及缺口跟进，"
        "历史持仓、公司报表和公告传同一个 event_day。用持仓开盘分化、行业对照或反例核对假设。"
        '可按 news_id 查详情。证据充分时返回 {"queries":[],"evidence_ids":["所用编号"],"reason":"足够的原因"}，'
        "无可跟进线索也可以返回空数组。证据列表仅列出部分查询记录。")
    limit = 22000
    for attempt in (1, 2):
        prompt = planner_prompt(context, limit)
        observe(attempt, len(prompt), "等待回复", None)
        try:
            answer = backend.build_messages_and_create_chat_completion(
                prompt, instruction, json_mode=True, reject_empty_response=True)
        except EmptyChatCompletionError as exc:
            observe(attempt, len(prompt), "空回复", str(exc))
            if attempt == 2:
                raise RuntimeError("RD 查数规划连续两次没有可用正文；已保留此前完成的查询。") from exc
            limit = min(13000, len(prompt) * 3 // 4)
            instruction = "上次没有返回可见正文。本次仅输出查询 JSON。\n" + instruction
        else:
            observe(attempt, len(prompt), "已回复", None)
            return answer


def parse_plan(text, *, allow_done=False, reuse=None):
    # Some compatible gateways wrap JSON in a Markdown fence or append a note.
    text = text.rsplit("</think>", 1)[-1]
    decoder = json.JSONDecoder()
    for i, char in enumerate(text):
        if char != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(text, i)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("queries"), list):
            queries = obj["queries"]
            if allow_done and not queries:
                if reuse is not None:
                    ids = obj.get("evidence_ids", [])
                    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
                        continue
                    reuse.update(ids=ids, reason=obj.get("reason") if isinstance(obj.get("reason"), str) else None)
                return []
            if queries and all(isinstance(q, dict) and isinstance(q.get("tool"), str)
                                               and isinstance(q.get("arguments", {}),dict) for q in queries):
                return queries
    raise ValueError("模型未返回有效的 queries 数组")


def auction_query(query, catalog):
    if "auction_segments" in catalog and query["tool"] in ("stock_news", "stock_disclosures"):
        args = query.get("arguments", query)
        if args.get("end") and not args.get("event_day"):
            args = {k: v for k, v in args.items() if k != "tool"}
            return dict(tool=query["tool"], arguments=dict(args, event_day=args["end"]))
    return query


def collect_evidence(brief, choose, execute, *, search_log=None, on_batch=None, initial_entries=(), completed_batches=0):
    """Let RD use each tool result to choose its next query within the research window."""
    audit = list(initial_entries)
    funds = brief.get("funds", [])
    fund = funds[0] if len(funds) == 1 else None
    if not 0 <= completed_batches <= 6 or bool(completed_batches) != bool(audit):
        raise ValueError("保存的查数批数与已有回执不一致")
    if search_log is not None and search_log.get("stop"):
        return audit
    available = brief.get("tools", {})
    shared_ids = [row["evidence_id"] for row in brief.get("observations", []) if row.get("evidence_id")
                  and row["request"]["tool"] != "read_evidence" and row.get("result")
                  and not (row["result"].get("gap") or row["result"].get("error")
                           or row["result"].get("status") in ("failed", "outside_coverage"))]
    seen = {request_key(auction_query(entry["request"], available), fund) for entry in audit}
    for batch in range(completed_batches + 1, 7):
        if search_log is not None:
            search_log["planning_batches"] = batch
        context = dict(brief, prior_tool_results=prompt_evidence(audit)) if audit else brief
        answer = choose(context)
        reuse = {}
        known_ids = set(shared_ids) | {row.get("evidence_id") or f"RD-{i}" for i,row in enumerate(audit, 1)}
        def decode(text):
            queries = parse_plan(text, allow_done=bool(audit or shared_ids), reuse=reuse)
            if not queries and not set(reuse.get("ids", [])) <= known_ids:
                raise ValueError("只能引用本轮已取得的证据编号")
            return queries
        try:
            queries = decode(answer)
        except ValueError:
            correction = ("请重新选择查询并只返回 JSON 对象，格式为 "
                          '{"queries":[{"tool":"目录中的名称","arguments":{}}]}。'
                          "每条包含字符串 tool，本批最多四条。已有回执足够时允许空数组，只引用本轮已取得的编号。")
            queries = decode(choose(dict(context, format_correction=correction)))
        if not queries and (reuse.get("ids") or (not audit and shared_ids)):
            if search_log is not None:
                search_log.update(batches=batch - 1, stop="RD 选择复用已有证据，无需新增查询", available_evidence=shared_ids,
                                  relied_on=reuse.get("ids", []), reason=reuse.get("reason"))
            break
        fresh = []
        for query in queries:
            query = auction_query(query, available)
            key = request_key(query, fund)
            if key not in seen:
                seen.add(key)
                fresh.append(query)
                if len(fresh) == 4:
                    break
        if not fresh:
            lead = next_lead(audit, available, fund, "rd")
            if not lead:
                if search_log is not None:
                    search_log.update(batches=batch - 1, stop="没有新增查询或尚待跟进的工具线索")
                break
            entry, = execute([lead["request"]])
            entry["followup"] = dict(reason=lead["reason"], parent=lead["parent"])
            seen.add(request_key(lead["request"], fund))
            entries = [entry]
        else:
            entries = execute(fresh)
            for entry in entries:
                link = evidence_link(audit, entry["request"])
                if link:
                    entry["followup"] = link
        audit.extend(entries)
        if search_log is not None:
            search_log["batches"] = batch
        if on_batch:
            on_batch(batch, entries)
    else:
        if search_log is not None:
            search_log.update(batches=6, stop="已达查询批次上限", remaining=next_lead(audit, available, fund, "rd"))
    return audit


def prompt_evidence(audit, prefix="RD"):
    """Keep complete tool results in the audit; summarize long series for the LLM."""
    output = []
    for i, entry in enumerate(audit, 1):
        result = entry["result"]
        rows = result.get("rows", {})
        if "summary" not in result and len(rows) > 8:
            days = sorted(rows)
            stats = {}
            for field in rows[days[0]]:
                values = [rows[day][field] for day in days if rows[day][field] is not None]
                if values:
                    stats[field] = dict(count=len(values), min=min(values), max=max(values), mean=mean(values))
            result = dict(source=result["source"], symbol=result["symbol"], returned_dates=[days[0], days[-1]],
                          sessions=len(days), statistics=stats, sample={d: rows[d] for d in days[-3:]})
        item = {k: entry[k] for k in ("request", "evidence_id", "role", "followup") if entry.get(k)}
        item.setdefault("evidence_id", f"{prefix}-{i}")
        output.append(dict(item, result=compact_result(result)))
    return output


def read_evidence(args, round_record):
    """Page an original result from this round only, without fetching the source again."""
    key, offset = args.get("evidence_id"), args.get("offset", 0)
    if not isinstance(key, str) or type(offset) is not int or offset < 0:
        raise ValueError("需要有效的证据编号和非负整数 offset")
    receipt, _, field = key.partition(":")
    for group, prefix in (("trading_queries", "Trading"), ("rd_queries", "RD")):
        for i, entry in enumerate(round_record.get(group, ()), 1):
            if (entry.get("evidence_id") or f"{prefix}-{i}") != receipt:
                continue
            if field and key not in role_facts({receipt: entry}):
                raise ValueError("该回执没有指定的事实编号")
            if entry["request"]["tool"] == "read_evidence":
                raise ValueError("请用被读取的原始证据编号")
            source = compact_json(entry["result"])
            if offset >= len(source):
                raise ValueError("offset 超出原文长度")
            end = min(offset + 1200, len(source))
            return dict(evidence_id=receipt, source_tool=entry["request"]["tool"], receipt_page=source[offset:end],
                        offset=offset, next_offset=end if end < len(source) else None, total_chars=len(source))
    raise ValueError("本轮没有该证据编号")


def query_tools(requests, catalog, *, provider, python, database, tickers, symbols=(), etf_tools=None, round_record=None):
    if not isinstance(requests, list) or not 1 <= len(requests) <= 4:
        raise ValueError("查数计划需要一至四个工具请求")
    audit = []
    for query in requests:
        if not isinstance(query, dict):
            raise ValueError("工具请求格式无效")
        name = query.get("tool")
        try:
            if name == "read_evidence" and name in catalog:
                result = read_evidence(query.get("arguments", query), round_record or {})
            elif etf_tools is not None and name in etf_tools.catalog:
                # In auction research a date range ending on the event must respect
                # the same decision time as an explicit event_day lookup.
                query = auction_query(query, catalog)
                result = etf_tools.lookup(query)
            elif name == "auction_segments" and name in catalog:
                result = auction_segments(provider, catalog[name], query.get("arguments", query).get("day"))
            elif name == "research_universe" and name in catalog:
                spec = catalog[name]
                args = query.get("arguments", query)
                start, end = spec["window"]
                day = date.fromisoformat(args.get("day", end)).isoformat()
                offset = args.get("offset", 0)
                if not start <= day <= end or type(offset) is not int or offset < 0:
                    raise ValueError("股票池查询日期或分页无效")
                members = symbols
                if not spec["custom"]:
                    lines = (Path(provider) / "instruments" / (spec["market"]+".txt")).read_text().splitlines()
                    members = [code.upper() for code, lo, hi in map(str.split, filter(str.strip, lines)) if lo <= day <= hi]
                members = sorted(set(members))
                params = dict(symbols=members, start=start, day=day)
                response = subprocess.run([str(python), str(Path(__file__).with_name("rd_training_context.py")),
                    "--universe", str(provider)], input=json.dumps(params), text=True, encoding="utf-8",
                    capture_output=True, timeout=120, check=True)
                result = dict(json.loads(response.stdout), market=spec["market"], members=len(members),
                              offset=offset, symbols=members[offset:offset+50])
            elif name == "archived_reports" and name in catalog:
                result = snapshot(database, end_of_day(catalog[name]["cutoff"]), tickers=tickers)
            elif name in catalog and name in ("training_bars", "auction_outcomes"):
                spec = catalog[name]
                lower, upper = spec["window"]
                args = query.get("arguments", query)
                if not isinstance(args, dict):
                    raise ValueError("行情查询参数应为对象")
                fields = args.get("fields", spec["fields"] if name == "auction_outcomes" else None)
                start = date.fromisoformat(args.get("start", lower)).isoformat()
                end = date.fromisoformat(args.get("end", upper)).isoformat()
                if not isinstance(fields, list) or not fields or not all(f in spec["fields"] for f in fields):
                    raise ValueError("必须选择目录中的行情字段")
                if not lower <= start <= end <= upper:
                    raise ValueError("日期超出训练窗口")
                symbol = str(args.get("symbol", spec["symbol"])).upper()
                allowed = {spec["symbol"], *symbols}
                if symbol.isdigit():
                    matches = [s for s in allowed if s[2:] == symbol]
                    if len(matches) == 1:
                        symbol = matches[0]
                if symbol not in allowed:
                    raise ValueError("标的不在本次查询范围内")
                params = dict(symbol=symbol, fields=list(dict.fromkeys(fields)), start=start, end=end)
                response = subprocess.run([str(python), str(Path(__file__).with_name("rd_training_context.py")),
                                           "--bars", str(provider)], input=json.dumps(params), text=True,
                                          encoding="utf-8", capture_output=True, timeout=90, check=True)
                result = json.loads(response.stdout)
                if name == "training_bars" and "auction_segments" in catalog:
                    result = {"feature_timing": AUCTION_FEATURE_TIMING, **result}
            else:
                raise ValueError("工具不在目录中")
        except (ValueError, TypeError, subprocess.SubprocessError) as exc:
            result = {"gap": str(exc) if isinstance(exc, ValueError) else type(exc).__name__}
        audit.append({"request": query, "result": result})
    return audit
