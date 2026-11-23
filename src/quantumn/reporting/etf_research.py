"""Export a stored ETF research run for reading outside SQLite."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from decimal import Decimal
from tempfile import NamedTemporaryFile

from quantumn.reporting.etf_review import stored_reviews


MODES = {"daily": "收盘日报", "deep": "深度归因", "evidence": "数据检查"}
ROLES = {
    "trader_v2": "研究简报", "risk_manager_v2": "最终风险意见", "etf_analyst_v2": "ETF 分析",
    "market_analyst_v2": "市场分析", "news_analyst_v2": "新闻分析", "research_manager_v2": "研究经理意见",
    "safe_analyst_v2": "防御情景", "index": "指数分析", "sector": "行业分析", "financials": "财报分析",
    "sentiment": "市场情绪", "bull": "多方观点", "bear": "空方观点", "risky": "乐观风险情景", "neutral": "中性风险情景",
}


def write_text(path, content):
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        temp.write_text(content, encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def export_run(database, ticker, run_id):
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM etf_research WHERE id=? AND ticker=?", (run_id, ticker)).fetchone()
    if row is None:
        raise ValueError("未找到该 ETF 的记录")
    record = dict(row)
    bundle = record["evidence"] = json.loads(record["evidence"])
    reports = record["reports"] = json.loads(record["reports"])
    day = record["as_of"][:10]
    mode = record["mode"]
    folder = database.parent / "reports" / f"{day}_{ticker}_{mode}_{run_id}"
    folder.mkdir(parents=True, exist_ok=True)
    report_path = folder / "报告.md"
    data_path = folder / "完整记录.json"
    lines = [f"# {ticker} · {day} · {MODES[mode]}", "",
             f"观察区间从 {bundle['start']} 至 {record['as_of']}。生成时间为 {record['created_at']}。", "",
             f"运行记录 `{run_id}`", ""]
    if record["model"]:
        lines.extend([f"模型为 `{record['model']}`。", ""])
    if bundle.get("replay_of"):
        lines.extend([f"历史回放沿用记录 `{bundle['replay_of']}` 的行情和候选新闻，本次重新生成分析。", ""])
    if bundle.get("validation_note"):
        lines.extend(["**验收记录**　" + bundle["validation_note"], ""])
    lines.extend(["[查看完整证据和各角色原始输出](完整记录.json)", ""])
    if bundle.get("report_revision"):
        lines.extend(["## 本次修订", "", bundle["report_revision"]["note"], "",
                      "[修订前的原始记录](修订前记录.zip)", ""])
    if bundle.get("gaps"):
        lines.extend(["## 数据缺口", ""] + [f"- {gap}" for gap in bundle["gaps"]] + [""])
    facts = bundle.get("verified_facts")
    if facts:
        lines.extend(["## 程序核算的事实", "", facts["basis"], ""])
        price = facts.get("price")
        if price:
            lines.append(f"- 最高收盘 {price['highest'][1]}（{price['highest'][0]}），最低收盘 {price['lowest'][1]}（{price['lowest'][0]}），最新 {price['last']}。")
        for field, label in (("tracking_index", "跟踪指数"), ("nav", "单位净值"), ("broad_market", "沪深300"),
                             ("financials", "财报披露"), ("news", "候选新闻")):
            if field in facts["coverage"]:
                lines.append(f"- {label}最新日期 {facts['coverage'][field]['latest'] or '缺失'}。")
        m = facts.get("matched", {})
        if "excess_pp" in m:
            lines.append(f"- 同期 {m['from']} 至 {m['to']}，ETF {m['etf_pct']}%，指数 {m['index_pct']}%，差 {m['excess_pp']} 个百分点。")
        h = facts.get("holdings")
        if h:
            lines.append(f"- 披露于 {h['published']}，最大单股 {h['largest_stock']} 权重 {h['largest_weight_pct']}%，前 {h['count']} 家合计 {h['top10_weight_pct']}%。")
        for period, metrics in facts.get("financial_groups", {}).items():
            for metric, label in (("net_profit", "亏损"), ("operating_cash_flow", "经营现金流为负")):
                if metric in metrics:
                    group = metrics[metric]
                    codes = group["negative_codes"]
                    lines.append(f"- {period} 报告期，前十大持仓中有该指标的 {group['covered']} 家里，"
                                 f"{label} {len(codes)} 家，合计权重 {group['negative_weight_pct']:.2f}%"
                                 f"（{'、'.join(codes) or '无'}）。")
        lines.append("")
    if "attribution_events" in bundle:
        capture = bundle.get("event_capture")
        if capture:
            lines.extend(["## 本次事件采集", "",
                          f"本轮本地读取完成于 {capture['archive_read_at']}，新闻整理完成于 {capture['news_read_at']}，"
                          f"报告记录完成于 {record['created_at']}。逐条来源、公开时间、取得时间上界与状态见完整记录的 event_capture。", ""])
        lines.extend(["## 宏观、政策与持仓事件归因", "",
                      "北京时间；列出本地已归档且在截止时可见的事件。同日收益供比较，盘中消息需分时数据验证。", ""])
        panel = (facts or {}).get("attribution", {})
        for e in bundle["attribution_events"]:
            lines.append(f"- {e['published']} · {e['category']} · {e['stage']} · {e['title']}。{e['detail']} "
                         f"首个可观察交易日 {e['session'] or '待核'}。"
                         + (f"实施日 {e['effective']}。" if e.get("effective") else "")
                         + ("（窗口前背景）" if e["prior_context"] else "")
                         + f" [来源]({e['source']})" + (f" [附件]({e['reference']})" if e.get("reference") else ""))
        if not bundle["attribution_events"]:
            lines.append("本地事件档案在该窗口没有匹配记录，宏观与政策覆盖待核。")
        for d, item in sorted(panel.get("event_sessions", {}).items()):
            numbers = "、".join(f"{c} {v:+.2f}%" for c,v in item["returns_pct"].items())
            if item.get("index_pct") not in (None, ""):
                numbers += f"、标的跟踪指数 {float(item['index_pct']):+.2f}%"
            lines.append(f"- {d} {item['basis']}：{numbers}。")
        lines.append("")
    if bundle.get("fund_products"):
        product = bundle["fund_products"][-1]
        def yi(field):
            return f"{Decimal(product[field]) / 100_000_000:,.2f}"
        lines.extend(["## 基金季度产品资料", "",
                      f"报告期末 {product['period_end']}，披露于 {product['published_date']}。"
                      f"[季报原文]({product['report_url']})", "",
                      f"- 期末基金资产净值 {yi('assets_cny')} 亿元，期末总份额 {yi('closing_shares')} 亿份。",
                      f"- 期初 {yi('opening_shares')} 亿份，全季申购 {yi('subscriptions')} 亿份，"
                      f"赎回 {yi('redemptions')} 亿份，拆分变动 {yi('split_change')} 亿份。"])
        if "total_share_change" in product:
            lines.append(f"- 全季净申购 {yi('net_subscriptions')} 亿份，含拆分的总份额变化 {yi('total_share_change')} 亿份。")
        lines.extend(["- 精确数值和对应原文行见完整记录的 evidence.fund_products。", ""])
    for role in dict.fromkeys(["trader_v2", "risk_manager_v2", *reports]):
        if role in reports:
            lines.extend([f"## {ROLES.get(role, role)}", "", reports[role], ""])
    audit = bundle.get("research_audit", {})
    if audit:
        if audit["tools"] or audit.get("tool_limits"):
            lines.extend(["## 分析中补查的证据", ""])
            for key, tool in audit["tools"].items():
                roles = "、".join(ROLES.get(role, role) for role in dict.fromkeys(tool["roles"]))
                if tool.get("origin"):
                    triggers = {"preflight": "程序预查", "model": "模型补查"}
                    uses = "、".join(dict.fromkeys(triggers.get(u["trigger"], u["trigger"]) for u in tool.get("uses", [])))
                    roles = f"{roles} · {tool['origin']} {uses}"
                lines.append(f"- {key} · {roles} · {tool['topic']} · {tool['query'] or '程序核算事实'}")
                if tool.get("name") in ("get_index_data", "get_market_breadth", "get_sector_daily_tool"):
                    result = tool.get("result")
                    if isinstance(result, dict):
                        observations = result.get("indexes") or [result.get("csi300_ma20_breadth", result)]
                        for obs in observations:
                            source = obs.get("source", "")
                            if isinstance(source, list):
                                source = "、".join(source)
                            label = obs.get("basis") or obs.get("classification") or obs.get("name", "")
                            latest = obs.get("latest_date")
                            if latest:
                                lines.append(f"  - {label} · 来源 {source} · 最新 {latest}（{obs['status']}）")
                            elif obs.get("gap"):
                                lines.append(f"  - {obs['gap']}")
            for role, limit in audit.get("tool_limits", {}).items():
                lines.append(f"- {ROLES.get(role, role)}：{limit}")
            lines.extend(["", "逐项返回值见同目录完整记录的 evidence.research_audit.tools。", ""])
        for key, label in (("debate", "多空论证"), ("risk_debate", "风险讨论")):
            if audit[key]:
                lines.extend([f"## {label}逐轮记录", ""])
                for turn in audit[key]:
                    lines.extend([f"### 第 {turn['round']} 轮 · {ROLES.get(turn['role'], turn['role'])}",
                                  "", turn["text"], ""])
        reviews = record["reviews"] = stored_reviews(database, run_id)
        lines.extend(["## 到期复盘", "", "五日核验比较 ETF 与跟踪指数的同期涨幅。stronger / weaker 按差值正负评分，"
                      "abstain 跳过方向评分。文字中的区间、事件因果和绝对涨跌尚未自动评分。", ""])
        if not reviews:
            lines.append(bundle.get("review_window", {}).get("gap", "无已登记观点"))
        for entry in reviews:
            c = entry["contract"]
            result = entry["outcome"] or {"status": "pending"}
            lines.extend([f"### {ROLES.get(entry['role'], entry['role'])}", "",
                          f"{'前瞻' if entry['forward'] else '历史回放'} · 截止 {c['window']['due']} · "
                          f"{c['view']['direction']} · {result['status']}", "", c["view"]["hypothesis"], "",
                          f"证据：{c['view'].get('evidence', '未登记')}。失效条件：{c['view'].get('invalidation', '未登记')}。", ""])
            if entry["outcome"]:
                lines.extend([json.dumps(result, ensure_ascii=False), ""])
            if entry["reflection"]:
                lines.extend([entry["reflection"], ""])
    if not reports:
        lines.extend(["## 证据概览", "", f"- 本地目标 ETF 行情 {len(bundle['prices'])} 条",
                      f"- 本地持仓公司财报 {len(bundle['financials'])} 份",
                      f"- 去重后的候选新闻 {len(bundle['news'])} 条", ""])
        coverage = bundle.get("market_coverage", {})
        if coverage:
            lines.extend(["## 在线行情覆盖", "", "| 标的 | 日期数 | 最新日期 | 各来源返回行数 |",
                          "|---|---:|---|---|"])
            for symbol, status in coverage.items():
                counts = "、".join(f"{name} {n}" for name, n in status["provider_rows"].items())
                lines.append(f"| {symbol} | {status['rows']} | {status['latest'] or '缺失'} | {counts} |")
            lines.append("")
        for field, label in (("tracking_index", "跟踪指数"), ("nav", "单位净值")):
            dates = [row["date"] for row in bundle.get(field, [])]
            lines.append(f"- {label}覆盖 {len(dates)} 天，最新 {max(dates, default='无数据')}")
        metrics = bundle.get("online", {}).get("baostock/profit")
        if metrics is not None:
            total = len((bundle.get("disclosed_holdings") or {}).get("holdings", []))
            lines.append(f"- BaoStock 取得 {len(metrics)} / {total} 家已披露重仓股的盈利指标")
        lines.extend(["", "## 候选新闻", ""])
        for item in bundle["news"]:
            lines.append(f"- {item['published']}　{item['title']}")
    write_text(data_path, json.dumps(record, ensure_ascii=False, indent=2) + "\n")
    write_text(report_path, "\n".join(lines).rstrip() + "\n")
    return report_path.resolve(), data_path.resolve()
