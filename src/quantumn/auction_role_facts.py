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
            paired = summary.get("down_then_up_days")
            if paired is None and isinstance(result.get("rows"), dict) and len(result["rows"]) == summary["aligned"]:
                # Older receipts carry the daily pairs but no precomputed count.
                highs = [row for row in result["rows"].values() if row.get("gap_pct", 0) > 0]
                if len(highs) == summary["high_opens"] and all(
                    row.get("before_pct") is not None and row.get("after_pct") is not None for row in highs
                ):
                    paired = sum(row["before_pct"] < 0 < row["after_pct"] for row in highs)
            if paired is not None:
                facts[f"{receipt}:down_then_up_days"] = dict(kind="paired", symbol=result.get("symbol"),
                    window=summary["window"], high_opens=summary["high_opens"], count=paired)
            examples = summary.get("matched_examples")
            if isinstance(examples,dict) and examples and all(
                    isinstance(row,dict) and row.get("gap_pct") is not None and row.get("after_pct") is not None
                    for row in examples.values()):
                facts[f"{receipt}:matched_examples"] = dict(kind="examples", rows=examples)
        if tool == "macro_events":
            for i, row in enumerate(result.get("events", [])):
                facts[f"{receipt}:event{i + 1}"] = dict(kind="event",event_day=row["session"],
                    **{k:row.get(k) for k in ("title","category","published","detail","source")})
        if tool == "lookup_news" and args.get("event_day"):
            data = result.get("result", {})
            for i, row in enumerate(data.get("events", []) if isinstance(data, dict) else []):
                facts[f"{receipt}:event{i + 1}"] = {
                    "kind": "event", "event_day": args["event_day"],
                    **{k: row.get(k) for k in ("title", "category", "published", "detail", "source")},
                }
    return facts


def fact_text(key, fact):
    if fact["kind"] == "examples":
        return f"[{key}] 高开日对照样本（仅限所列日期）：" + "；".join(
            f"{day} 缺口 {row['gap_pct']:+.4f}%，约09:35至收盘 {row['after_pct']:+.4f}%"
            for day,row in fact["rows"].items())
    if fact["kind"] == "paired":
        return (f"[{key}] {fact['window'][0]} 至 {fact['window'][1]} 的 {fact['high_opens']} 个高开日中，"
                f"开盘至约09:35下跌且同日约09:35至收盘上涨的有 {fact['count']} 日。")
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
    for name, series in brief.get("series", {}).items():
        if series["window"]:
            start, end = series["window"]
            present = "、".join(f"{field} {count} 条" for field, count in series["values_by_field"].items())
            parts.append(f"{name} {start} 至 {end}（{present}）")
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


FACT_REF = re.compile(r"\[(E-[a-fA-F0-9]+:(?:before_pct|after_pct|down_then_up_days|matched_examples|event\d+))\]")
MEASURE = r"[+＋\-−]?\d+(?:\.\d+)?\s*(?:%|％|bps?(?![a-z])|个?基点)"
STAT_LABEL = r"中位数?|均值|平均(?:收益率?)?|(?<![a-z_])(?:mean|median)(?:_pct)?(?![a-z_])"
STAT_VALUE = r"\s*(?:约等于|约为|约|为|是|达到|高达|低至|达|[:：=])?\s*"
AVERAGE = re.compile(rf"({STAT_LABEL}){STAT_VALUE}({MEASURE})", re.I)
STAT_PAIR = re.compile(rf"({STAT_LABEL})\s*[/、与和]\s*({STAT_LABEL})\s*(?:分别)?{STAT_VALUE}"
                       rf"({MEASURE})\s*[/、与和]\s*({MEASURE})", re.I)
NET_RESULT = re.compile(r"(?:扣费(?:后)?(?:净)?收益|净收益|净增益|策略增益|相对基线(?:提高|提升|改善|增益))"
                        r"(?:率|差|中位数|均值)?\s*(?:约为|约|为|是|达到|达|提升|提高|改善|[:：=])?\s*" + MEASURE, re.I)
DOWN_COUNT = re.compile(r"(?:下跌|收跌|回落|为负|down\s*[=:：])\s*(\d+)(?:\s*/\s*(\d+)|\s*(?:个?交易日|天|日|次)|(?=\s*(?:$|[、，,）)\]。])))"
                        r"|(\d+)\s*(?:个?(?:下跌|回落)(?:交易日|日)|(?:个?交易日|天|日)(?:下跌|收跌))")
PERIODS = {
    "before_pct": r"before_pct|前段|开盘\s*(?:至|到|→|[-–])\s*约?\s*0?9[:：]35",
    "after_pct": r"after_pct|后段|约?\s*0?9[:：]35\s*(?:后|以后|(?:至|到|→|[-–])\s*收盘)",
}
PAIRED_COUNT = re.compile(r"(?:先跌后涨(?:的?高开日)?|down_then_up_days(?:/high_opens)?)\s*(?:有|为|占|共|[:：=])?\s*"
                          r"(\d+)(?:\s*/\s*(\d+))?(?:\s*[天日])?")
PAIRED_LEADING = re.compile(r"(\d+)(?:\s*/\s*(\d+))?\s*(?:个高开日|天|日)(?:属|为|呈现)?[“\"]?先跌后涨")
PERIOD_MARKER = "|".join(PERIODS.values())
CLAIM_BREAK = re.compile(rf"[，,]|(?:、|以及|但在|而在|而|但)\s*(?={PERIOD_MARKER}|先跌后涨|down_then_up_days)")
RECEIPT_REF = re.compile(r"\b(E-[a-fA-F0-9]+)(?::(?:before_pct|after_pct|down_then_up_days|matched_examples|event\d+))?(?![a-zA-Z0-9])", re.ASCII)
POPULATION_COUNT = re.compile(r"(\d+)\s*个?\s*高开(?:交易)?日|高开日\s*(\d+)\s*[个天日]")
OTHER_POPULATION = re.compile(r"扣费|净收益|低开日|平开日|指数收益|超额收益|子样本|子组|分组|阈值|超过|大于|小于|低于|高于|筛选|验证期|评估期|样本外|[<>≥≤]")


def sample_candidates(keys, facts, context):
    # Receipt hashes sometimes end in six digits and are not instrument codes.
    prose = RECEIPT_REF.sub("", context)
    symbols = set(re.findall(r"(?<![\d.])(?:SH|SZ|BJ)?(\d{6})(?![\d.])", prose, re.I))
    days = re.findall(r"\d{4}-\d{2}-\d{2}", prose)
    return [k for k in keys if (not symbols or symbols == {str(facts[k]["symbol"])[-6:]})
            and (not days or days == list(facts[k]["window"]))]


def verify_paired(claim, raw_claim, context, paired, matched):
    counts = [*PAIRED_COUNT.finditer(claim), *PAIRED_LEADING.finditer(claim)]
    majority = re.search(r"(?:多数|大多数|大部分|几乎所有)高开日(?:都|呈现|为|是|出现)?先跌后涨", claim)
    if not counts and not majority:
        return
    refs = FACT_REF.findall(raw_claim)
    sources = set(RECEIPT_REF.findall(raw_claim))
    keys = [k for k in paired if (not refs or k in refs) and (not sources or k.split(":")[0] in sources)]
    keys = sample_candidates(keys, paired, context)
    if len(keys) != 1:
        return f"「{claim.strip()}」请引用对应样本的同日配对计数"
    key, = keys
    path = paired[key]
    # A subsequent question about grouping these observed days does not change
    # the population of the count already stated.
    population = context
    if counts:
        end = len(context) - len(claim) + max(m.end() for m in counts)
        population = context[:end] + re.split(r"是否|能否", context[end:], maxsplit=1)[0]
    population = PAIRED_LEADING.sub("", population)
    # “先跌后涨高开日 30 日” is a numerator, not a second population of 30.
    population = PAIRED_COUNT.sub("", population)
    denominators = re.findall(r"分母\s*(?:为|是|[:：=])?\s*(\d+)", population)
    if (any(int(m[1]) != path["count"] or (m[2] and int(m[2]) != path["high_opens"]) for m in counts)
            or any(int(n) != path["high_opens"] for n in denominators)
            or any(int(a or b) != path["high_opens"] for a, b in POPULATION_COUNT.findall(population))
            or OTHER_POPULATION.search(population)
            or (majority and 2 * path["count"] <= path["high_opens"] and not re.search(r"不能|不足以|并非|是否|无法", claim))):
        return f"「{claim.strip()}」请核对同一天的两段收益。{fact_text(key, path)}"
    if matched is not None:
        matched.append(key)


def verify_segment(claim, scope, sentence, segments):
    """Resolve the population and period before comparing any quoted number."""
    cited = {k for k in FACT_REF.findall(scope) if k in segments}
    periods = {p for p, pattern in PERIODS.items() if re.search(pattern, RECEIPT_REF.sub("", scope))}
    sources = set(RECEIPT_REF.findall(scope)) & {k.split(":")[0] for k in segments}
    candidates = [k for k in (cited or segments) if (not periods or k.rsplit(":", 1)[1] in periods)
                  and (not sources or k.split(":")[0] in sources)]
    candidates = sample_candidates(candidates, segments, sentence)
    if len(candidates) != 1 or len(periods) > 1 or not (cited or periods):
        options = "、".join(f"{v['period']} [{k}]" for k, v in segments.items())
        return None, f"该统计无法唯一对应时段和样本。可引用：{options}"
    key, = candidates
    fact = segments[key]
    # In a comparison, a number explicitly attributed to the full high-open
    # population is a reference value. Check it against that population.
    reference = re.search(r"(?:高于|低于|大于|小于|优于|弱于|[<>≥≤])\s*((?:全体|全部|全样本)高开日(?:的)?\s*"
                          r"(?:(?:before|after)_pct\s*)?(?:毛收益(?:率)?)?\s*(?:" + STAT_LABEL + ")" +
                          STAT_VALUE + MEASURE + ")", claim, re.I)
    population = sentence
    # Compare the full-sample reference in parentheses without assigning it to the proposed subgroup.
    comparator = re.search(r"(?:对|与|相比于|相较于)(全样本|全体高开日|全部高开日)(?:同口径)?[（(]", claim)
    if comparator and not re.search(MEASURE+"|"+DOWN_COUNT.pattern,claim[:comparator.start()],re.I):
        population=claim[comparator.start(1):]
    if reference and len(re.findall(MEASURE, claim, re.I)) == 1 and not re.search(r"验证期|评估期|样本外", sentence):
        population = reference[1]
    if OTHER_POPULATION.search(population):
        return None, f"[{key}] 是训练期全体高开日的毛收益，无法验证该口径"
    counts = POPULATION_COUNT.findall(PAIRED_LEADING.sub("", sentence))
    if any(int(a or b) != fact["high_opens"] for a, b in counts):
        return None, f"所写高开日样本数与 [{key}] 不符"
    averages = list(AVERAGE.finditer(claim))
    measures = re.findall(MEASURE, claim, re.I)
    if len(measures) != len(averages):
        return None, f"请标明 [{key}] 中每个收益数字对应的统计指标"
    for match in averages:
        label, measure = match.groups()
        number = re.match(r"[+-]?\d+(?:\.\d+)?", measure.translate(str.maketrans("＋−", "+-")))[0]
        expected = fact["median_pct" if label.lower().startswith(("中位","median")) else "mean_pct"]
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
    paired = {k: v for k, v in facts.items() if v["kind"] == "paired"}
    for key in FACT_REF.findall(text):
        if key not in facts:
            issues.append(f"引用 {key} 无对应工具记录")
    for sentence in re.split(r"[。；;！？\n]", text):
        cited_events = [facts[k] for k in FACT_REF.findall(sentence) if k in facts and facts[k]["kind"] == "event"]
        clause = FACT_REF.sub("", sentence)
        if not clause.strip():
            continue
        if segments:
            populations = {v["high_opens"] for v in segments.values()}
            if (len(populations)==1 and not OTHER_POPULATION.search(clause)
                    and not re.search(r"若|假设|例如|最近|抽取|其中|部分|这组|反例|前\d+|后\d+|先跌后涨",clause)):
                for count in re.findall(r"(?<![\d.])(\d+)\s*个高开(?:交易)?日(?:中|里|的|内|共|[，。；\s]|$)",clause):
                    if int(count) not in populations:
                        issues.append(f"高开日样本数 {count} 与全期回执 {next(iter(populations))} 不符，若为子样本请标明筛选条件")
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
        for raw_claim in CLAIM_BREAK.split(sentence):
            claim = FACT_REF.sub("", raw_claim)
            claim = STAT_PAIR.sub(r"\1 \3、\2 \4", claim)
            if any(re.search(p, claim) for p in PERIODS.values()):
                last_period = claim
                scope = raw_claim
                # A single citation elsewhere in this sentence may qualify this period.
                if sum(bool(re.search(p, RECEIPT_REF.sub("", clause))) for p in PERIODS.values()) == 1:
                    scope = sentence
            elif any(k in segments for k in FACT_REF.findall(raw_claim)):
                scope = last_period + " " + raw_claim
            if re.search(r"若|如果|假设|例如|目标|拟检验|待验证|待检验|证伪|验收|尚待|计划", claim):
                continue
            context_claims.append(claim)
            if (paired or segments) and ("先跌后涨" in claim or "down_then_up_days" in claim):
                if issue := verify_paired(claim, raw_claim, "，".join(context_claims), paired, matched):
                    issues.append(issue)
            # Two endpoint prices verify a segment return, not how often a dip
            # occurred sometime inside that segment.
            if segments and re.search(r"(?:每个|所有)高开日.{0,6}都有(?:过)?一次.{0,4}(?:弱向早盘|盘中回落)", claim):
                if not re.search(r"不能|不足以|并非|是否|无法", claim):
                    issues.append(f"「{claim.strip()}」描述了段内路径。分段回执只能核对开盘至约09:35的端点收益，请引用实际下跌日数。")
            if segments and (AVERAGE.search(claim) and (re.search(rf"收益|高开日|09[:：]35|{PERIOD_MARKER}", clause) or any(k in segments for k in FACT_REF.findall(sentence)))
                             or DOWN_COUNT.search(claim)):
                key, issue = verify_segment(claim, scope, "，".join(context_claims), segments)
                if issue:
                    issues.append(f"「{raw_claim.strip()}」{issue}")
                elif matched is not None:
                    matched.append(key)
            if segments and (re.search(r"(?<![A-Za-z])AUC\s*(?:(?:达到|达|为|约|是|=|:|：|大于|高于|[<>≈≥])\s*)*\d", claim, re.I)
                             or NET_RESULT.search(claim)):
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
