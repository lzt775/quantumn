"""Ground pre-experiment claims in the receipts available to the Trading graph."""
import re
from datetime import date
from decimal import Decimal

from quantumn.auction_evidence import AUCTION_FEATURE_TIMING
from quantumn.research_followups import evidence_brief


def role_facts(records):
    """Stable field references resolve against the original tool response in the run."""
    facts = {}
    for receipt, record in records.items():
        tool, args = record["request"]["tool"], record["request"].get("arguments", {})
        result = record["result"]
        if not isinstance(result, dict):
            continue
        if tool == "auction_segments" and not args.get("day"):
            summary = result.get("summary", {})
            if not isinstance(summary, dict) or not all(k in summary for k in ("window", "aligned", "high_opens")):
                continue
            for field, period in (("before_pct", "开盘至约09:35"), ("after_pct", "约09:35至收盘")):
                stats = summary.get(field)
                if isinstance(stats, dict) and stats.get("median") is not None and stats.get("down") is not None:
                    facts[f"{receipt}:{field}"] = {
                        "kind": "segment", "period": period, "window": summary["window"], "symbol": result.get("symbol"),
                        "sessions": summary["aligned"], "high_opens": summary["high_opens"],
                        "median_pct": stats["median"], "mean_pct": stats.get("mean"),
                        "down": stats["down"], "basis": "高开日分段毛收益，单位%",
                    }
        if tool == "lookup_news" and args.get("event_day"):
            data = result.get("result", {})
            for i, row in enumerate(data.get("events", []) if isinstance(data, dict) else []):
                facts[f"{receipt}:event{i + 1}"] = {
                    "kind": "event", "event_day": args["event_day"],
                    **{k: row.get(k) for k in ("title", "category", "published", "detail", "source")},
                }
    return facts


def fact_text(key, fact):
    if fact["kind"] == "event":
        return (f"[{key}] {fact['event_day']} 查询窗口命中《{fact['title']}》（{fact['category']}），"
                f"公开于 {fact['published']}。{fact['detail'] or ''} 原文 {fact['source'] or '未提供'}")
    mean = "" if fact["mean_pct"] is None else f"，均值 {fact['mean_pct']:+.4f}%"
    return (f"[{key}] {fact['window'][0]} 至 {fact['window'][1]} 的 {fact['high_opens']} 个高开日，"
            f"{fact['period']}毛收益中位数 {fact['median_pct']:+.4f}%{mean}，下跌 {fact['down']} 日。")


def receipt_observations(receipt_id, record):
    """Describe only what this tool returned, even when the role never writes a report."""
    if not receipt_id:
        return []
    facts = role_facts({receipt_id: record})
    if facts:
        return [{"id": key, "text": fact_text(key, fact)} for key, fact in facts.items()]
    brief = evidence_brief(record["result"])
    tool = record["request"]["tool"]
    parts = [str(brief.get("source") or tool)]
    window = brief.get("window")
    if isinstance(window, (list, tuple)) and len(window) == 2:
        parts.append(f"窗口 {window[0]} 至 {window[1]}")
    if brief.get("cutoff"):
        parts.append(f"截止 {brief['cutoff']}")
    for field, label in (("matched", "命中条数"), ("holdings_count", "回执中的持仓条数"),
                         ("rows_count", "行情行数"), ("reports_count", "返回报告数"),
                         ("events_count", "返回事件数")):
        if isinstance(brief.get(field), int):
            parts.append(f"{label} {brief[field]}")
    gap = brief.get("gap") or brief.get("error")
    if gap:
        parts.append(f"查询缺口：{gap}")
    data = record["result"]
    if tool in ("stock_disclosures", "stock_news") and isinstance(data, dict) and data.get("items"):
        first = data["items"][0]
        if isinstance(first, dict):
            title = first.get("公告标题") or first.get("新闻标题") or first.get("title")
            published = first.get("公告时间") or first.get("发布时间") or first.get("published_date")
            if title and published:
                parts.append(f"首条返回《{title}》，公开日期 {published}")
    if tool == "lookup_market" and isinstance(data, dict) and isinstance(data.get("result"), dict):
        quarterly = data["result"].get("quarterly_product")
        if isinstance(quarterly, dict) and quarterly.get("title") and quarterly.get("published_date"):
            parts.append(f"《{quarterly['title']}》披露于 {quarterly['published_date']}")
    if len(parts) == 1:
        parts.append("查询回执已归档")
    return [{"id": receipt_id, "text": f"[{receipt_id}] " + "，".join(parts)}]


FACT_REF = re.compile(r"\[(E-[a-fA-F0-9]+:(?:before_pct|after_pct|event\d+))\]")
MEASURE = r"[+＋\-−]?\d+(?:\.\d+)?\s*(?:%|％|bps?(?![a-z])|个?基点)"
AVERAGE = re.compile(r"(中位数?|均值|平均(?:收益率?)?)\s*(?:约为|约|为|是|达|[:：=])?\s*(" + MEASURE + ")", re.I)
DOWN_COUNT = re.compile(r"(?:下跌|收跌|回落|为负)\s*(\d+)(?:\s*/\s*(\d+)\s*(?:个?交易日|天|日|次)?|\s*(?:个?交易日|天|日|次))|(\d+)\s*个?(?:下跌|回落)(?:交易日|日)")
PERIODS = {
    "before_pct": r"开盘\s*(?:至|到|→|[-–])\s*约?\s*0?9[:：]35",
    "after_pct": r"(?:约?\s*0?9[:：]35\s*(?:后|以后|(?:至|到|→|[-–])\s*收盘))",
}


def verify_segment(claim, scope, sentence, segments):
    """Resolve the population and period before comparing any quoted number."""
    cited = {k for k in FACT_REF.findall(scope) if k in segments}
    periods = {p for p, pattern in PERIODS.items() if re.search(pattern, scope)}
    candidates = [k for k in (cited or segments) if not periods or k.rsplit(":", 1)[1] in periods]
    symbols = set(re.findall(r"(?<![\d.])(?:SH|SZ|BJ)?(\d{6})(?![\d.])", sentence, re.I))
    days = re.findall(r"\d{4}-\d{2}-\d{2}", sentence)
    if symbols:
        candidates = [k for k in candidates if symbols == {str(segments[k]["symbol"])[-6:]}]
    if days:
        candidates = [k for k in candidates if days == list(segments[k]["window"])]
    if len(candidates) != 1 or len(periods) > 1 or not (cited or periods):
        return None, "请明确分段统计的时段和证据编号"
    key, = candidates
    fact = segments[key]
    if re.search(r"扣费|净收益|低开日|平开日|指数收益|超额收益|子样本|子组|分组|阈值|超过|大于|小于|低于|高于|筛选|验证期|评估期|样本外|[<>≥≤]", sentence):
        return None, f"[{key}] 是训练期全体高开日的毛收益，无法验证该口径"
    counts = re.findall(r"(\d+)\s*个?\s*高开(?:交易)?日", sentence)
    if any(int(n) != fact["high_opens"] for n in counts):
        return None, f"所写高开日样本数与 [{key}] 不符"
    averages = list(AVERAGE.finditer(claim))
    measures = re.findall(MEASURE, claim, re.I)
    if len(measures) != len(averages):
        return None, f"请标明 [{key}] 中每个收益数字对应的统计指标"
    for match in averages:
        label, measure = match.groups()
        number = re.match(r"[+-]?\d+(?:\.\d+)?", measure.translate(str.maketrans("＋−", "+-")))[0]
        expected = fact["median_pct" if label.startswith("中位") else "mean_pct"]
        if expected is None:
            return None, f"[{key}] 未提供{label}"
        value = Decimal(number)
        actual = Decimal(str(expected)) * (1 if measure.endswith(("%", "％")) else 100)
        # Half a unit of the displayed precision accommodates rounded source values.
        if abs(actual - value) > Decimal(5).scaleb(value.as_tuple().exponent - 1) or (actual * value < 0):
            return None, f"{label} {measure} 与 [{key}] 不符"
    for match in DOWN_COUNT.finditer(claim):
        count, denominator, leading = match.groups()
        if int(count or leading) != fact["down"] or (denominator and int(denominator) != fact["high_opens"]):
            return None, f"下跌日计数与 [{key}] 不符"
    return key, None


def report_conflicts(text, facts, *, matched=None):
    """Reject unsupported *realized* quantities; targets and untested hypotheses remain valid."""
    issues = []
    # An archived final report may reproduce source-rendered rows. Strip only
    # a full exact match. Any edited number or attribution still goes through.
    for key, fact in facts.items():
        text = text.replace(fact_text(key, fact), f"[{key}]")
    segments = {k: v for k, v in facts.items() if v["kind"] == "segment"}
    for key in FACT_REF.findall(text):
        if key not in facts:
            issues.append(f"引用 {key} 无对应工具记录")
    for sentence in re.split(r"[。；;！？\n]", text):
        cited_events = [facts[k] for k in FACT_REF.findall(sentence) if k in facts and facts[k]["kind"] == "event"]
        clause = FACT_REF.sub("", sentence)
        if not clause.strip():
            continue
        if segments:
            for assertion in re.split(r"[，,；;]", clause):
                if (re.search(r"\$?gap\b.{0,20}(?:错位一日|错位一天|属于|包含|对应|代表|实际是|是).{0,8}"
                              r"(?:次日|明日|下一交易日|T\s*\+\s*1)|\$?gap\b.{0,12}整体错位一[日天]",
                              assertion, re.I)
                        and not re.search(r"是否|假设|若|不能|并非|并不|不(?:是|代表|属于|包含)|待(?:核对|验证)", assertion)):
                    issues.append("请按竞价快照的字段定义核对日期。" + AUCTION_FEATURE_TIMING)
            # Compare an explicitly claimed elapsed interval, not the minute on the clock.
            duration = re.search(r"(?:开盘(?:[（(]0?9[:：]30[)）])?|0?9[:：]30)\s*(?:至|到|→|[-–])\s*约?\s*0?9[:：]35"
                                 r"[，,（(\s]*(?:即\s*)?(?:开盘后|共计|合计|一共|共|为|是|历时|时长为)?\s*约?\s*(\d+)\s*分钟", clause)
            if duration and int(duration[1]) != 5:
                issues.append("从 09:30 开盘到约 09:35 约为 5 分钟，请核对时长")
            for part in re.split(r"[，,]", clause):
                if (re.search(r"(?:回落|涨跌|下跌|上涨|走势|回吐|反弹).{0,16}(?:完全由|唯一(?:原因是|归因于))", part)
                        and not re.search(r"假设|待检验|待验证|能否|是否|[未无非不]|不能|无法", part)):
                    issues.append("分段行情无法判定唯一成因，请将因果解释列为待检验假设并写明反例")
        # Check short claims separately so a hypothetical condition cannot license a
        # different observed result in the same sentence.
        scope = sentence
        last_period = ""
        context_claims = []
        for raw_claim in re.split(r"[，,]", sentence):
            claim = FACT_REF.sub("", raw_claim)
            if any(re.search(p, claim) for p in PERIODS.values()):
                last_period = claim
                scope = raw_claim
                # A single citation elsewhere in this sentence may qualify this period.
                if sum(bool(re.search(p, clause)) for p in PERIODS.values()) == 1:
                    scope = sentence
            elif any(k in segments for k in FACT_REF.findall(raw_claim)):
                scope = last_period + " " + raw_claim
            if re.search(r"若|如果|假设|例如|目标|拟检验|待验证|待检验|证伪|验收|尚待|计划", claim):
                continue
            context_claims.append(claim)
            if segments and (re.search(r"中位(?:数)?|均值|平均", claim) and (re.search(r"收益|高开日|09[:：]35", clause) or any(k in segments for k in FACT_REF.findall(sentence)))
                             and re.search(MEASURE, claim, re.I)
                             or DOWN_COUNT.search(claim)):
                key, issue = verify_segment(claim, scope, "，".join(context_claims), segments)
                if issue:
                    issues.append(issue)
                elif matched is not None:
                    matched.append(key)
            if segments and (re.search(r"(?<![A-Za-z])AUC\s*(?:(?:达到|达|为|约|是|=|:|：|大于|高于|[<>≈≥])\s*)*\d", claim, re.I)
                             or (re.search(r"扣费(?:后)?收益|净收益|净增益|策略增益|相对基线(?:提高|提升|增益|改善)", claim)
                                 and re.search(MEASURE, claim, re.I))):
                issues.append("本次处于查数提案阶段，尚无候选预测评估或扣费账本供引用")
            if (cited_events and re.search(r"(?:半导体|产业)政策(?:发布|事件|公告|新闻|落地|出台)", claim)
                    and not re.search(r"假设|[未无非]|不能|并非|缺乏|欠缺|排除|无法", claim)
                    and not any("政策" in str(f["category"]) or "政策" in str(f["title"]) for f in cited_events)):
                issues.append("所引事件记录不支持产业政策分类，请保留工具返回的标题和类别")

        # An event-window lookup is a source for observed releases. A search term
        # is not an event title. Require the stored title/category to be rendered
        # by reference for affirmative dated reports of a macro/policy hit.
        for key, fact in facts.items():
            if fact["kind"] != "event":
                continue
            day = date.fromisoformat(fact["event_day"])
            day_pattern = rf"(?<!\d)(?:{day.isoformat()}|0?{day.month}[/月.-]0?{day.day}日?)(?!\d)"
            if (re.search(day_pattern, clause) and re.search(r"利率|通胀|FOMC|CPI|产业政策|半导体政策|美联储", clause, re.I)
                    and re.search(r"(?:仅|共|命中|有|查到|返回)\s*(?:[1-9]\d*|[一二三两])\s*条", clause)):
                issues.append(f"{day} 的宏观或政策命中请用工具标题、类别和详情的引用 [{key}]")
    return list(dict.fromkeys(issues))


def render_report(text, facts, *, matched=None):
    """Append source-derived values just once even if a fact is cited multiple times."""
    if matched is None:
        matched = []
        report_conflicts(text, facts, matched=matched)
    keys = dict.fromkeys([*FACT_REF.findall(text), *matched])
    if not keys:
        return text
    return text + "\n\n引用事实\n" + "\n".join(fact_text(k, facts[k]) for k in keys)
