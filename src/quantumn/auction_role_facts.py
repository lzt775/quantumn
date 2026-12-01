"""Ground pre-experiment claims in the receipts available to the Trading graph."""
import re
from datetime import date
from decimal import Decimal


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
            for field, period in (("before_pct", "开盘至约09:35"), ("after_pct", "约09:35至收盘")):
                stats = summary.get(field)
                if isinstance(stats, dict) and stats.get("median") is not None:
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
