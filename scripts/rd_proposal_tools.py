"""Read-only, training-window tools for Trading and RD research proposals."""
import json
from datetime import date
from pathlib import Path
import subprocess
from statistics import mean

from quantumn.auction_evidence import auction_segments
from quantumn.research_followups import evidence_link, next_lead, request_key

if __package__:
    from .rd_trading_evidence import end_of_day, snapshot
else:
    from rd_trading_evidence import end_of_day, snapshot


def tool_catalog(symbol, fields, train):
    catalog = {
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


def parse_plan(text, *, allow_done=False):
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
                return []
            if 1 <= len(queries) <= 4 and all(isinstance(q, dict) and isinstance(q.get("tool"), str)
                                               and isinstance(q.get("arguments", {}),dict) for q in queries):
                return queries
    raise ValueError("模型未返回有效的 queries 数组")


def collect_evidence(brief, choose, execute, *, search_log=None):
    """Let RD use each tool result to choose its next query within the research window."""
    audit = []
    seen = set()
    funds = brief.get("funds", [])
    fund = funds[0] if len(funds) == 1 else None
    available = brief.get("tools", {})
    for batch in range(1, 7):
        context = dict(brief, prior_tool_results=prompt_evidence(audit)) if audit else brief
        answer = choose(context)
        try:
            queries = parse_plan(answer, allow_done=bool(audit))
        except ValueError:
            correction = ("请重新选择查询并只返回 JSON 对象，格式为 "
                          '{"queries":[{"tool":"目录中的名称","arguments":{}}]}。'
                          "每条包含字符串 tool，本批最多四条；首次查询至少一条。")
            queries = parse_plan(choose(dict(context, format_correction=correction)), allow_done=bool(audit))
        fresh = []
        for query in queries:
            key = request_key(query, fund)
            if key not in seen:
                seen.add(key)
                fresh.append(query)
        if not fresh:
            lead = next_lead(audit, available, fund, "rd")
            if not lead:
                if search_log is not None:
                    search_log.update(batches=batch, stop="没有新增查询或尚待跟进的工具线索")
                break
            entry, = execute([lead["request"]])
            entry["followup"] = dict(reason=lead["reason"], parent=lead["parent"])
            seen.add(request_key(lead["request"], fund))
            audit.append(entry)
            continue
        entries = execute(fresh)
        for entry in entries:
            link = evidence_link(audit, entry["request"])
            if link:
                entry["followup"] = link
        audit.extend(entries)
    else:
        if search_log is not None:
            search_log.update(batches=batch, stop="已达查询批次上限", remaining=next_lead(audit, available, fund, "rd"))
    return audit


def prompt_evidence(audit):
    """Keep complete tool results in the audit; summarize long series for the LLM."""
    output = []
    for entry in audit:
        result = entry["result"]
        rows = result.get("rows", {})
        if "summary" in result and "rows" in result:
            result = {key: value for key, value in result.items() if key != "rows"}
        elif len(rows) > 8:
            days = sorted(rows)
            stats = {}
            for field in rows[days[0]]:
                values = [rows[day][field] for day in days if rows[day][field] is not None]
                if values:
                    stats[field] = dict(count=len(values), min=min(values), max=max(values), mean=mean(values))
            result = dict(source=result["source"], symbol=result["symbol"], returned_dates=[days[0], days[-1]],
                          sessions=len(days), statistics=stats, sample={d: rows[d] for d in days[-3:]})
        output.append(dict(request=entry["request"], result=result))
    return output


def query_tools(requests, catalog, *, provider, python, database, tickers, symbols=(), etf_tools=None):
    if not isinstance(requests, list) or not 1 <= len(requests) <= 4:
        raise ValueError("查数计划需要一至四个工具请求")
    audit = []
    for query in requests:
        if not isinstance(query, dict):
            raise ValueError("工具请求格式无效")
        name = query.get("tool")
        try:
            if etf_tools is not None and name in etf_tools.catalog:
                # In auction research a date range ending on the event must respect
                # the same decision time as an explicit event_day lookup.
                if "auction_segments" in catalog and name in ("stock_news", "stock_disclosures"):
                    args = query.get("arguments", query)
                    if args.get("end") and not args.get("event_day"):
                        args = {k: v for k, v in args.items() if k != "tool"}
                        query = dict(tool=name, arguments=dict(args, event_day=args["end"]))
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
            else:
                raise ValueError("工具不在目录中")
        except (ValueError, TypeError, subprocess.SubprocessError) as exc:
            result = {"gap": str(exc) if isinstance(exc, ValueError) else type(exc).__name__}
        audit.append({"request": query, "result": result})
    return audit
