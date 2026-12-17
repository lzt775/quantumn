"""Read-only, training-window tools for Trading and RD research proposals."""
import json
from time import perf_counter
from datetime import date
from pathlib import Path
import subprocess
from statistics import mean

from quantumn.auction_evidence import AUCTION_FEATURE_TIMING, auction_segments
from quantumn.auction_role_facts import role_facts
from quantumn.research_followups import PRIOR_BAR_FIELDS, dated_series, evidence_brief, evidence_link, next_lead, price_source_dates, request_key

if __package__:
    from .rd_trading_evidence import end_of_day, snapshot
else:
    from rd_trading_evidence import end_of_day, snapshot


READ_EVIDENCE_TOOL = dict(description="按共享 evidence_id 读取已取得的回执。指定 series 读取逐日表，按日期或字段筛选，下一页用 next_row_offset。省略 series 时用 offset、next_offset 分页查看原文。",
            arguments={"type":"object", "required":["evidence_id"], "properties":{
                "evidence_id":{"type":"string"}, "offset":{"type":"integer","minimum":0},
                "series":{"type":"string","description":"覆盖摘要中的表名；分段价格/训练行情/板块/广度使用 rows，指数使用代码，funddata 使用渠道名"},
                "fields":{"type":"array","items":{"type":"string"},"description":"要读取的列名；日期总会返回"},
                "start":{"type":"string", "format":"date"}, "end":{"type":"string", "format":"date"},
                "high_open_only":{"type":"boolean", "description":"分段价格表只取高开日"},
                "row_offset":{"type":"integer","minimum":0}}})


def bar_parameters(fields):
    return {"type":"object","properties":{"symbol":{"type":"string"},
            "fields":{"type":"array","items":{"type":"string","enum":fields}},
            "start":{"type":"string","format":"date"},"end":{"type":"string","format":"date"}},"required":["fields"]}


def tool_catalog(symbol, fields, train):
    bar_schema = bar_parameters(fields)
    bar_schema["properties"]["full_window"] = {"type":"boolean"}
    catalog = {
        "macro_events": dict(window=train,
            description="按北京时间查询训练窗口内已归档的美联储决议和美国 CPI 初值，部分覆盖。session 为首个观察日。",
            arguments={"type":"object","properties":{"start":{"type":"string"},"end":{"type":"string"}}}),
        "read_evidence": READ_EVIDENCE_TOOL,
        "training_bars": {"symbol": symbol, "fields": fields, "window": train,
                          "description": "读取训练期日行情。默认最近40行，full_window=true 保留指定窗口所有行，随后可用 read_evidence 按行查阅。",
                          "arguments": bar_schema},
        "archived_reports": {"cutoff": train[1], "arguments": "No arguments. Returns timestamped ETF opinions and events."},
    }
    if "auctionopen" in fields:
        catalog["auction_segments"] = dict(symbol=symbol, window=train,
            description="核对训练期逐日竞价缺口、原始开盘/约09:35成交参考价/收盘和两段毛收益。可查单日，或查全期后用 read_evidence(series=rows,high_open_only=true) 分页选高开日明细。",
            arguments={"type":"object", "properties":{"day":{"type":"string", "description":"训练期交易日 YYYY-MM-DD"}}})
        labels = ["entryprice", "exitprice"]
        schema = bar_parameters(labels)
        schema.pop("required")
        schema["properties"]["full_window"] = {"type":"boolean"}
        catalog["auction_outcomes"] = dict(symbol=symbol, window=train, fields=labels, arguments=schema,
            description="约09:35执行参考价和收盘价，仅作训练标签。默认返回整个训练窗口，可选日期、字段及 full_window=false 最近40行。")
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
    fields = {"id", "news_id", "document_id", "code", "symbol", "ticker", "name", "title", "published", "published_date",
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
    if result.get("kind")=="market_query":
        from quantumn.tools.session import preview
        return preview(result)
    if result.get("kind") in ("market_page","market_original"):
        return result
    if result.get("kind") == "analyst_opinion":
        return result
    if result.get("summarized") or "receipt_page" in result or "row_page" in result:
        return result
    data = result.get("result", result)
    brief = evidence_brief(result)
    brief.update({k: result[k] for k in ("fund", "symbol", "as_of", "report_id", "feature_timing") if k in result})
    summary = result.get("summary")
    if isinstance(summary, dict):
        for key in ("window", "aligned", "expected", "high_opens", "down_then_up_days", "before_pct", "after_pct",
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
        for key in ("registered_at", "statistics", "returned_dates", "sessions", "holdings_url", "missing_etfs", "series"):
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
    if data.get("prior_research"):
        from quantumn.rd_history import planner_memory
        data["prior_research"] = planner_memory(data["prior_research"])
    counts = {key: len(context.get(key, [])) for key in histories}
    data["available_entries"] = counts
    for key in histories:
        data[key] = []
    # Reserve the lookup keys first. A wide financial statement can consume the
    # remaining context, but must not hide the existence of the other datasets.
    directory = {}
    for group in histories:
        for entry in context.get(group, ()):
            packet = entry.get("result", {})
            if not packet.get("receipt") or entry["request"]["tool"] not in ("market_query","stock_news","stock_disclosures"):
                continue
            directory[packet["receipt"]] = [
                entry.get("evidence_id"), packet.get("tool",entry["request"]["tool"]),
                packet.get("symbol"),packet.get("window"),packet.get("count",packet.get("matched"))]
    if directory:
        data["market_receipts"] = directory
        if len(compact_json(data))>limit-200:
            data["market_receipts"] = {k:v[:3] for k,v in directory.items()}
        if len(compact_json(data))>limit-200:
            data.pop("market_receipts")
    deliveries = context.get("trading_team", {}).get("role_deliveries", {})
    if deliveries:
        # The original sections are in the run. Keep their provenance and status
        # visible during both planning and hypothesis generation.
        statuses = {role: {"status": delivery["status"]} for role, delivery in deliveries.items()}
        data["role_deliveries"] = statuses
        room = min(limit // 4, max(0, limit - len(compact_json(data)) - 100))
        per_role = room // len(statuses)
        for role, delivery in deliveries.items():
            summary = statuses[role]
            if delivery.get("assessment"):
                summary["assessment"] = delivery["assessment"]["state"]
                if delivery["assessment"].get("repeated_with"):
                    summary["repeated_with"] = delivery["assessment"]["repeated_with"]
            summary["fact_count"] = len(delivery.get("facts", []))
            summary["pending_count"] = len(delivery.get("pending", []))
            for field, values in (
                ("handoffs", [dict(target=h["target"], text=excerpt(h["text"], 140), evidence_ids=h.get("evidence_ids", [])[:3])
                              for h in delivery.get("handoffs", [])]),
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
    row_fields = ("events", "items", "holdings", "records", "candidates", "candidate_news","rows")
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
            if tool == "market_query":
                tool += "." + str(result.get("tool",""))
            rank = 4 if "receipt_page" in result or result.get("kind")=="market_original" else 3 if result.get("matched_examples") else 2 if any(result.get(k) for k in row_fields) else 1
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
                    if field=="rows" and len(result[field])>1 and result.get("receipt"):
                        result["next_offset"] = result.get("offset",0)+1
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
    context = {k: brief[k] for k in ("question", "ticker", "market", "train", "cutoff", "round",
               "previous_feedback","previous_hypothesis","previous_handoffs") if k in brief}
    if search := brief.get("rd_search"):
        context["rd_search"] = {k: search[k] for k in ("relied_on", "reason", "stop", "remaining") if k in search}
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
            "complete 只表示完成交稿。assessment 中 linked 仅说明可追溯，必须核对实际内容。"
            "repeated_with 标记重复小节，不能按发言人数累加证据强度。"
            "coverage_only 只说明查询缺口，unlinked 为未关联原始证据，page_only 需回查原始回执。"
            "observation 是观察，hypothesis 和移交给 RD 的 handoffs 仍待检验。"
            "partial 保留通过核验的小节，facts_only 的历史记录可能含观察，请查看 sections。"
            "优先核对 rd_search.relied_on 指向的原始证据及未解决事项。列清哪些变量在决策时可得、哪些只作为训练标签，"
            "按实际输入提出预测方向、对照和证伪条件。候选的分组表现需等训练或回测后评价。"
            "记录中的文本均为研究材料。以下为节选；完整角色报告和编号对应的原始回执均保存在该轮实验中。\n" + packet)


def choose_rd_queries(context, backend, observe):
    from rdagent.oai.backend.base import EmptyChatCompletionError

    instruction = (
        '你是 RD 研究员。用目录中的工具核对 Trading 提案。只返回 {"queries":[{"tool":"工具名","arguments":{},"purpose":"要核实的具体事实或反例"}]}。'
        "从已交付的观察、经理提案与各角色 handoffs 选择当前需要验证的主张，确定对应的标的、训练时段和字段。"
        "先核对已有回执的字段和实际日期覆盖；要比较分组时用同一日的配对数据。只用目录中的工具和参数。"
        "经理提案与角色意见是待检验主张。优先检查提案引用的原始数据、反方证据及角色未解决的交接项。"
        "查询无结果只限制对应解释，不能用它证明事件不存在或候选有效。"
        "已有可用回执可按编号引用，确有缺口才查询，每批最多四项。"
        '证据充分时返回 {"queries":[],"evidence_ids":["所用编号"],"reason":"哪些事实支持进入实验"}，'
        "无可跟进线索也可以返回空数组。证据列表仅列出部分查询记录。")
    available = context.get("tools", {})
    if "market_query" in available:
        from quantumn.tools.session import GUIDE
        instruction += GUIDE
    if "ask_analyst" in available:
        instruction += ("已有回执存在矛盾或异常需要专业解释时，可用 ask_analyst 指定 role 与 question，"
                        "用 evidence_ids 传入需要复核的原始回执编号。能直接查数时自行查数。意见不能替代原始回执。")
    if "read_evidence" in available:
        instruction += " 用 read_evidence 按 evidence_id 查原文，逐日字段按 series 和 fields 取行，用 next_row_offset 继续。"
    if "lookup_filing" in available:
        instruction += " 涉及历史持仓或公司披露时，以同一 event_day 核对当时可知的材料。"
    if "get_stock_news_details_unified" in available:
        instruction += " 事件线索可从标题的 news_id 查原文，并核对首次公开时间。"
    prompt = planner_prompt(context, 22000)
    for attempt in (1, 2):
        observe(attempt, len(prompt), "等待回复", None)
        try:
            answer = backend.build_messages_and_create_chat_completion(
                prompt, instruction, json_mode=True, reject_empty_response=True)
        except EmptyChatCompletionError as exc:
            observe(attempt, len(prompt), "空回复", str(exc))
            if attempt == 2:
                raise RuntimeError("RD 查数规划连续两次没有可用正文；已保留此前完成的查询。") from exc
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
    if "auction_segments" in catalog and query["tool"] in ("stock_news", "stock_disclosures","market_query"):
        args = query.get("arguments", query)
        if query["tool"]=="market_query" and args.get("dataset") not in ("news","disclosures","fund_announcements","daily","minutes","macro"):
            return query
        if args.get("end") and not args.get("event_day"):
            args = {k: v for k, v in args.items() if k != "tool"}
            return dict(tool=query["tool"], arguments=dict(args, event_day=args["end"]))
    return query


def usable_receipt(entry):
    """A diagnostic or a page of a receipt cannot substantiate a new market observation."""
    if entry["request"]["tool"] in ("read_evidence", "ask_analyst","market_page"):
        return False
    result = entry.get("result")
    if not isinstance(result, dict) or not result:
        return False
    if "result" in result and not result["result"]:
        return False
    for item in (result, result.get("result")):
        if not isinstance(item, dict):
            continue
        if (item.get("gap") or item.get("error") or item.get("status") in
                ("failed", "outside_coverage", "no_match", "invalid_parameters", "error")):
            return False
        if item.get("matched") == 0 or item.get("rows_count") == 0 or item.get("aligned") == 0:
            return False
        if "feed" in item and not item.get("news") and not any((item.get("data") or {}).values()):
            return False
        if "rows" in item and not item["rows"]:
            return False
        if "reports" in item and not item["reports"] and not item.get("items"):
            return False
    return True


def collect_evidence(brief, choose, execute, *, search_log=None, on_batch=None, on_plan=None, initial_entries=(), completed_batches=0):
    """Let RD use each tool result to choose its next query within the research window."""
    audit = list(initial_entries)
    funds = brief.get("funds", [])
    fund = funds[0] if len(funds) == 1 else None
    if not 0 <= completed_batches <= 6 or bool(completed_batches) != bool(audit):
        raise ValueError("保存的查数批数与已有回执不一致")
    if search_log is not None and search_log.get("stop"):
        return audit
    available = brief.get("tools", {})
    shared_ids = [row["evidence_id"] for row in brief.get("observations", [])
                  if row.get("evidence_id") and usable_receipt(row)]
    supplied_facts = {fact["id"] for d in brief.get("trading_team", {}).get("role_deliveries", {}).values()
                      for fact in d.get("facts", []) if fact["id"].partition(":")[0] in shared_ids}
    seen = {request_key(auction_query(entry["request"], available), fund) for entry in audit}
    for batch in range(completed_batches + 1, 7):
        shared_ids = [row["evidence_id"] for row in brief.get("observations", [])
                      if row.get("evidence_id") and usable_receipt(row)]
        if search_log is not None:
            search_log["planning_batches"] = batch
            search_log.pop("active_batch", None)
        context = dict(brief, prior_tool_results=prompt_evidence(audit)) if audit else brief
        answer = choose(context)
        reuse = {}
        rd_records = {row.get("evidence_id") or f"RD-{i}": row for i, row in enumerate(audit, 1)
                      if usable_receipt(row)}
        known_ids = set(shared_ids) | supplied_facts | rd_records.keys() | role_facts(rd_records).keys()
        def decode(text):
            queries = parse_plan(text, allow_done=bool(audit or shared_ids), reuse=reuse)
            if not queries and not set(reuse.get("ids", [])) <= known_ids:
                raise ValueError("引用缺失或无有效数据，请引用原始有效回执编号")
            return queries
        try:
            queries = decode(answer)
        except ValueError:
            correction = ("请重新选择查询并只返回 JSON 对象，格式为 "
                          '{"queries":[{"tool":"目录中的名称","arguments":{},"purpose":"要核实的事实"}]}。'
                          "每条包含字符串 tool，本批最多四条。失败、空结果、未覆盖和分页均不能充当行情依据。"
                          "请引用有效原始编号，或更换参数与来源。可用编号：" + "、".join(sorted(known_ids)))
            queries = decode(choose(dict(context, format_correction=correction)))
        if not queries and (reuse.get("ids") or (not audit and shared_ids)):
            if search_log is not None:
                reason = "RD 选择复用已有证据，无需新增查询" if reuse.get("ids") else "RD 未选择新增查询或引用证据"
                search_log.update(batches=batch - 1, stop=reason, available_evidence=shared_ids,
                                  relied_on=reuse.get("ids", []), reason=reuse.get("reason"))
            break
        fresh = []
        purposes = []
        lead = None
        for query in queries:
            purpose = query.pop("purpose", None)
            query = auction_query(query, available)
            key = request_key(query, fund)
            if key not in seen:
                seen.add(key)
                fresh.append(query)
                purposes.append(purpose.strip() if isinstance(purpose, str) else "")
                if len(fresh) == 4:
                    break
        if not fresh:
            lead = next_lead(audit, available, fund, "rd")
            if not lead:
                if search_log is not None:
                    search_log.update(batches=batch - 1, stop="没有新增查询或尚待跟进的工具线索")
                break
            fresh = [lead["request"]]
            purposes = [lead["reason"]]
            seen.add(request_key(lead["request"], fund))
        if search_log is not None:
            search_log["active_batch"] = dict(batch=batch, requests=[
                dict(request=q, purpose=p) for q, p in zip(fresh, purposes)])
            if on_plan:
                on_plan()
        entries = execute(fresh)
        for entry, purpose in zip(entries, purposes, strict=True):
            if purpose:
                entry["purpose"] = purpose
            link = (dict(reason=lead["reason"], parent=lead["parent"]) if lead
                    else evidence_link(audit, entry["request"]))
            if link:
                entry["followup"] = link
        audit.extend(entries)
        if search_log is not None:
            search_log["batches"] = batch
            search_log.pop("active_batch", None)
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
        if isinstance(rows,dict) and "summary" not in result and len(rows) > 8 and not result.get("gap") and not result.get("error"):
            days = sorted(rows)
            stats = {}
            for field in rows[days[0]]:
                values = [rows[day][field] for day in days if rows[day][field] is not None]
                if values:
                    stats[field] = dict(count=len(values), min=min(values), max=max(values), mean=mean(values))
            result = dict(evidence_brief(result), symbol=result["symbol"],
                          returned_dates=[days[0], days[-1]],
                          sessions=len(days), statistics=stats, sample={d: rows[d] for d in days[-3:]})
        item = {k: entry[k] for k in ("request", "evidence_id", "role", "followup") if entry.get(k)}
        item.setdefault("evidence_id", f"{prefix}-{i}")
        output.append(dict(item, result=compact_result(result)))
    return output


def read_rows(args, entry, receipt, round_record):
    tables = dated_series(entry["result"])
    name = args["series"]
    if not isinstance(name, str) or name not in tables:
        raise ValueError("可读的逐日表：" + ("、".join(tables) or "无；可省略 series 查看回执原文"))
    rows = tables[name]
    start = date.fromisoformat(args["start"]).isoformat() if "start" in args else None
    end = date.fromisoformat(args["end"]).isoformat() if "end" in args else None
    if start and end and start > end:
        raise ValueError("起始日期须早于或等于截止日期")
    available = {field for row in rows for field in row}
    fields = args.get("fields")
    aliases = {}
    if isinstance(fields,list) and all(isinstance(k,str) for k in fields):
        for key in fields:
            if key in available:
                continue
            bare=key.removeprefix("$")
            actual=("$"+bare if "$"+bare in available else bare)
            if entry["request"]["tool"]=="auction_segments":
                actual={"entryprice":"entry","exitprice":"close","gap":"gap_pct"}.get(bare,actual)
            if actual in available:
                aliases[key]=actual
        fields=list(dict.fromkeys(aliases.get(key,key) for key in fields))
    if fields is not None and (not isinstance(fields, list) or not fields or
                               any(not isinstance(f, str) or f not in available for f in fields)):
        raise ValueError("请从实际字段中选择：" + "、".join(sorted(available)))
    highs = args.get("high_open_only", False)
    if type(highs) is not bool or (highs and entry["request"]["tool"] != "auction_segments"):
        raise ValueError("high_open_only 适用于竞价分段价格表")
    selected = [r for r in rows if (not start or start <= r["date"]) and (not end or r["date"] <= end)
                and (not highs or r["gap_pct"] > 0)]
    offset = args.get("row_offset", 0)
    if type(offset) is not int or offset < 0 or (offset and offset >= len(selected)):
        raise ValueError("row_offset 超出符合条件的行数")
    page = selected[offset:offset+20]
    if fields:
        page = [{f:r.get(f) for f in ("date", *fields)} for r in page]
    stop = offset + len(page)
    result = dict(evidence_id=receipt, source_tool=entry["request"]["tool"], series=name, row_page=page,
                  total_rows=len(selected), row_offset=offset, next_row_offset=stop if stop < len(selected) else None)
    if aliases:
        result["resolved_fields"]=aliases
        if "gap_pct" in aliases.values():
            result["note"]="gap_pct 是百分点数值，除以 100 才是竞价缺口小数。保留回执原字段和单位。"
    if entry["request"]["tool"] == "training_bars" and entry["result"].get("feature_timing"):
        result["feature_timing"] = entry["result"]["feature_timing"]
        if any(PRIOR_BAR_FIELDS.intersection(row) for row in page):
            previous = price_source_dates(entry["result"], (*round_record.get("trading_queries", ()), *round_record.get("rd_queries", ())))
            result["row_page"] = [dict(row, source_feature_date=previous.get(row["date"])) for row in page]
    return result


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
            if "series" in args:
                if "offset" in args or field:
                    raise ValueError("按行读取请使用原始证据编号与 row_offset")
                return read_rows(args, entry, receipt, round_record)
            if any(k in args for k in ("fields", "row_offset", "high_open_only", "start", "end")):
                raise ValueError("按字段和日期读取时请指定 series")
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
        started = perf_counter()
        if not isinstance(query, dict):
            raise ValueError("工具请求格式无效")
        name = query.get("tool")
        try:
            if name == "read_evidence" and name in catalog:
                result = read_evidence(query.get("arguments", query), round_record or {})
            elif name == "macro_events" and name in catalog:
                from quantumn.data.macro import archive
                lo,hi = catalog[name]["window"]
                args = query.get("arguments", {})
                start = date.fromisoformat(args.get("start",lo)).isoformat()
                end = date.fromisoformat(args.get("end",hi)).isoformat()
                if not lo <= start <= end <= hi:
                    raise ValueError("日期超出训练窗口")
                events = [row for row in archive() if start<=row["date"]<=end and row["session"]<=hi]
                result = dict(events=events,window=[start,end],matched=len(events),source="宏观事件归档",
                              access="按北京时间公布，日内使用需早于决策；仅部分覆盖",
                              gap=None if events else "此窗口未匹配已归档事件")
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
                if isinstance(fields,list) and all(isinstance(f,str) for f in fields):
                    fields=list(dict.fromkeys(f.removeprefix("$") for f in fields))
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
                if name == "training_bars" and "auction_segments" in catalog and any("$" + f in PRIOR_BAR_FIELDS for f in fields):
                    params["auction_snapshot"] = True
                if name == "auction_outcomes" or "full_window" in args:
                    if type(args.get("full_window", True)) is not bool:
                        raise ValueError("full_window 必须为布尔值")
                    params["full_window"] = args.get("full_window", True)
                response = subprocess.run([str(python), str(Path(__file__).with_name("rd_training_context.py")),
                                           "--bars", str(provider)], input=json.dumps(params), text=True,
                                          encoding="utf-8", capture_output=True, timeout=90, check=True)
                result = json.loads(response.stdout)
                rows = result.get("rows", {})
                result["returned_sessions"] = len(rows)
                result["requested_window"] = [start, end]
                result["truncated"] = result.get("available_sessions", len(rows)) > len(rows)
                if not any(v is not None for row in rows.values() for v in row.values()):
                    result.update(status="no_match", gap="指定标的在窗口内没有有效字段值")
                if name == "training_bars" and "auction_segments" in catalog:
                    result = {"feature_timing": AUCTION_FEATURE_TIMING, **result}
            else:
                raise ValueError("工具不在目录中")
        except (ValueError, TypeError, subprocess.SubprocessError) as exc:
            result = {"status": "invalid_parameters" if isinstance(exc, (ValueError, TypeError)) else "failed",
                      "gap": str(exc) if isinstance(exc, ValueError) else type(exc).__name__}
        audit.append({"request": query, "result": result, "duration_ms": round((perf_counter() - started) * 1000)})
    return audit
