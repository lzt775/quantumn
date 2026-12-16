"""Specialist responsibilities, evidence selection and delivery diagnostics."""
import re

RD_ROLE_FOCUS = {
    "etf_analyst_v2": ("核对 ETF 产品及跟踪标的。按各回执的 series 分别交代单位净值、折溢价率和成交额"
                       "各自的可用日数和首末日期；一张快照留空时先核对其他来源。"
                       "引用已公布的折溢价或用同日、同口径市价和净值计算。成交额排名或全期极值需要逐行统计。"),
    "market_analyst_v2": "用同一标的、相同口径的价量序列比较正反实例，指出决策时已知特征与事后标签。分组预测和扣费增益交由 RD 验证。",
    "fundamentals_analyst_v2": "核对已披露报表的主体、报告期与公开日期，比较同口径指标，交代股票池覆盖。",
    "news_analyst_v2": "交付可在决策前对齐的事件、其影响对象和来源，或说明实际检索覆盖与归因限制。价量分组回测转交 RD。",
    "index": "用指数或股票池自己的回执与标的进行同日比较，标明跟踪指数、宽基或股票池的区别。日期无法配对时交代覆盖交集。",
    "sector": "核对行业基准、已披露权重股与标的是否同日分化，给出至少一个有来源的比较或说明对照缺口。",
    "financials": "核验成分股财报的报告期、首个可用日和权重覆盖，交付一个可追溯的财务变化或信息滞后观察。",
    "sentiment": "核实市场宽度、情绪代理的样本范围、首末日期及可用记录数。将单日水位与区间变化分开解释。",
    "bull": "选最有依据的有利情景，引用具体收益时段、计数和分母，指出相反实例及待检验条件。",
    "bear": "选多方的一条实际主张，用同标的、同日期口径的反例或样本频数回应；样本不足时写明可交由 RD 验证的反证。",
    "research_manager_v2": "从已交观察和交给RD的事项中选择有证据支持又可被证伪的问题。历史对照值与待估候选分别表述。",
    "trader_v2": "核对信号已知、可成交和收益计量三个时点；费用与仓位采用实验约束，待模拟核验的偏差交给 RD。",
    "risky": "以提案和交易员意见为依据，说明哪种情景会错失上涨，给出可在回测账本检查的条件。",
    "safe_analyst_v2": "审查继续持有和调仓各自的下行风险、成交成本与仓位约束，明确已有事实和待核算风险。",
    "neutral": "对照激进与保守意见的共同前提和关键分歧，给出可以区分两种解释的观测。",
    "risk_manager_v2": "结合交易员及三方风险意见列出影响研究有效性的实际分歧和检验顺序，标出哪些风险须等账本产生才能定量。",
}

# Preferences decide what to show first, never which research tools a role may use.
SOURCES = {
    "etf_analyst_v2": ("premium","shares","flows","nav","holdings","get_etf_fundamentals","lookup_market"),
    "market_analyst_v2": ("training_bars","auction_segments","daily","minutes","qfq","get_technical_indicators"),
    "news_analyst_v2": ("news","disclosures","fund_announcements","macro","stock_news","stock_disclosures","lookup_news"),
    "fundamentals_analyst_v2": ("income","balance","cashflow","disclosures","stock_financials"),
    "financials": ("lookup_filing","holdings","income","cashflow","balance","stock_financials"),
    "index": ("weights","members","research_universe","get_index_data","daily"),
    "sector": ("industry","business","counterparties","holdings","weights","get_sector_daily_tool"),
    "sentiment": ("get_market_breadth","research_universe","macro","treasury","news"),
}

DECISIONS = {
    "bull":"找出最支持假设的观察，并说明在什么条件下放弃它。",
    "bear":"回应多方已经提出的具体机制。区分相反数据和根本没有数据。",
    "research_manager_v2":"选择一项可区分竞争解释的实验，明确采纳哪条证据、保留哪项争议。",
    "trader_v2":"把方案转换为可执行的事件顺序，指出第一个可能无法成交或无法计价的环节。",
    "risky":"寻找过早退出的机会成本和有利行情中的反例。",
    "safe_analyst_v2":"指出在不利情景下的损失来源以及可以从账本验证的风险约束。",
    "neutral":"指出双方结论依赖的不同前提，设计能区分二者的同口径比较。",
    "risk_manager_v2":"按影响排序，明确哪些问题会使实验失效，哪些需要等模拟以后核实。",
}


def guidance(role, joint=True, datasets_only=False):
    sources = SOURCES.get(role, ())
    if datasets_only:
        from quantumn.tools.market import TOOLS
        sources = [key for key in sources if key in TOOLS]
    task = RD_ROLE_FOCUS[role] if joint else DECISIONS.get(role,"")
    if sources:
        task += " 优先查 " + "、".join(sources) + " 中与问题相关且目录实际提供的工具。"
        task += ("先核对自己负责的事实。发现缺口时先看共享回执，再换数据源、缩小日期或按标的下钻。"
                 "已有结果直接引用，未能补齐时写明查过的来源、缺项及它具体限制的判断。")
    else:
        task += " 先回应上游一条有证据的主张，补充自己的判断，省略重复的背景。"
    if joint:
        task += (" 研究问题给出的是任务，不能作为实测结论。能用当前工具查明的事项自己查。"
                 "需要模拟器或新因子才能检验的事项交给RD，说明样本、比较对象及失败条件。"
                 "没有事件依据只限制事件解释。缺少未来回测结果不能作为否定研究假设的依据。")
    return task


def primary_query(role, catalog, funds, train):
    """Bind an issuer only when the task unambiguously selects one."""
    if "market_query" not in catalog or not train:
        return
    if len(funds)==1:
        symbol = funds[0]
        dataset = {"etf_analyst_v2":"premium","index":"weights","sector":"holdings"}.get(role)
        from quantumn.data.etf_research import INDEX
        if dataset=="weights" and symbol.removeprefix("SH") not in INDEX:
            return
    elif not funds:
        universe = catalog.get("research_universe", {})
        bars = catalog.get("training_bars", {})
        examples = bars.get("optional_symbol",{}).get("examples",[])
        if not universe.get("custom") or len(examples)!=1:
            return
        symbol = examples[0]
        dataset = {"fundamentals_analyst_v2":"income","news_analyst_v2":"disclosures",
                   "sector":"industry","market_analyst_v2":"daily"}.get(role)
    else:
        return
    if dataset:
        return "market_query",dict(dataset=dataset,symbol=symbol)


def useful(result):
    if not isinstance(result,dict) or not result:
        return False
    if result.get("gap") or result.get("error") or result.get("status") in (
            "failed","invalid_parameters","unavailable","outside_coverage","no_match","permission_denied","rate_limited"):
        return False
    if result.get("matched")==0 or result.get("count")==0:
        return False
    if "result" in result:
        child = result["result"]
        return useful(child) if isinstance(child,dict) else bool(child)
    for key in ("rows","items","events","reports","text"):
        if key in result:
            return bool(result[key])
    return True


def relevant_receipts(role, records, own, upstream):
    """Keep all own queries. Add actual shared material, prioritising explicit citations."""
    cited = {i.split(":")[0] for d in upstream.values() for s in d.get("sections",[])
             for i in s.get("evidence_ids",[])}
    preferred = SOURCES.get(role,())
    ranked = []
    for key, record in records.items():
        if key in own or not useful(record["result"]):
            continue
        name = record["name"]
        if name in ("read_evidence","market_page"):
            continue
        dataset = record["request"].get("arguments",{}).get("dataset",name)
        if key in cited:
            ranked.append((0,key))
        elif dataset in preferred or name in preferred:
            ranked.append((1,key))
    ranked.sort(key=lambda x:x[0])
    return [key for _,key in ranked[:4]] + list(own)


def specialist_lead(role, records, question, available):
    """Follow an actual company or publication returned to this specialist."""
    if role not in ("news_analyst_v2","sector","financials","fundamentals_analyst_v2"):
        return
    own = [r for r in records.values() if role in r["roles"]]
    if "market_original" in available and not any(r["name"]=="market_original" for r in own):
        matches = []
        for record in own:
            result = record["result"]
            if not isinstance(result,dict) or not result.get("receipt"):
                continue
            for row in result.get("items", result.get("rows", [])):
                if not isinstance(row,dict) or not row.get("document_id"):
                    continue
                title = row.get("公告标题") or row.get("新闻标题") or row.get("title") or ""
                terms = ("订单","出货","业绩","季报","年度报告","半年度","分红","拆分","申购","赎回","增持","减持","出口","关税","回购","利率")
                score = sum(term in title and term in question for term in terms)
                if score:
                    matches.append((score,row.get("date",""),result["receipt"],row["document_id"],record["request"]))
        if matches:
            _,_,receipt,document,parent = max(matches,key=lambda x:x[:2])
            return dict(request=dict(tool="market_original",arguments=dict(receipt=receipt,document_id=document)),
                        parent=parent,reason="标题与课题关键词相符，查阅来源核对原文和日期")
    if role=="sector" and "market_query" in available:
        if any(r["request"].get("arguments",{}).get("dataset")=="industry" for r in own):
            return
        for record in reversed(own):
            result = record["result"]
            if not isinstance(result,dict) or result.get("tool")!="holdings":
                continue
            for hint in result.get("followups",[]):
                if hint.get("symbol"):
                    return dict(request=dict(tool="market_query",arguments=dict(dataset="industry",symbol=hint["symbol"])),
                                parent=record["request"],reason="核对披露持仓靠前公司的行业，保留样本限制")


def citations(text):
    return list(dict.fromkeys(re.findall(r"\[(E-[\w:-]+)\]", text)))


def repeated_sections(item, team):
    """Flag exact reuse of prose without penalizing shared numbers or citations."""
    def prose(section):
        text = re.sub(r"\[E-[\w:-]+\]|\s+", "", section["text"])
        return re.sub(r"^(?:假设|意见|观察)[：:]", "", text)
    current = {prose(s) for s in item["sections"] if s["kind"]!="fact"}
    current.discard("")
    return [role for role, previous in team.items()
            if previous is not item and any(prose(s) in current for s in previous["sections"] if s["kind"]!="fact")]


def assess(item, records):
    ids = list(dict.fromkeys(i.split(":")[0] for s in item["sections"] for i in s["evidence_ids"]))
    valid, empty, pages = [], [], []
    for key in ids:
        record = records.get(key)
        if not record or not useful(record["result"]):
            empty.append(key)
        elif record["name"] in ("read_evidence","market_page"):
            pages.append(key)
        else:
            valid.append(key)
    if item["status"] in ("unavailable","abstained","in_progress","facts_only"):
        state = item["status"]
    elif valid:
        state = "linked"
    elif empty:
        state = "coverage_only"
    elif pages:
        state = "page_only"
    else:
        state = "unlinked"
    return dict(state=state, sources=valid, gaps=empty, pages=pages,
                handoff_count=len(item.get("handoffs",[])), pending_count=len(item["pending"]))
