"""Route a question using explicit scope, available providers and research capabilities."""
from datetime import date
import re
from typing import Literal

from pydantic import BaseModel, Field

from quantumn.data.etf_research import INDEX
from quantumn.data.research_sources import POOLS
from quantumn.tools.market import TOOLS, normalize


class Request(BaseModel):
    question: str = Field(min_length=1, max_length=1200)
    symbol: str = ""
    mode: Literal["auto", "data", "analysis", "experiment", "deep_research"] = "auto"
    start: date
    end: date
    rounds: int = Field(default=1, ge=1)
    use_history: bool = False
    source: str = "auto"
    tools: list[str] = Field(default_factory=list)
    planner: Literal["native","deepagents"] = "native"
    depth: int = Field(default=3, ge=0, le=10)


def resolve(code):
    code = code.strip().upper()
    if code.startswith("US."):
        return normalize(code,us=True)
    if re.fullmatch(r"\d{6}", code):
        if code.startswith(("5", "6")):
            return "SH"+code
        if code.startswith(("15", "16", "30")):
            return "SZ"+code
    return normalize(code)


def plan(req):
    q = req.question.strip()
    if not q or req.start > req.end:
        raise ValueError("请填写研究问题并检查日期区间")
    found = re.findall(r"(?<![A-Za-z0-9])(?:US\.[A-Z]{1,6}|(?:SH|SZ)?\d{6}(?:\.(?:SH|SZ))?)(?![A-Za-z0-9])", q.upper())
    raw = req.symbol.strip() or (found[0] if found else "")
    if not raw and re.search("CPI|PMI|PPI|美债|美国国债|FOMC|通胀|美联储|采购经理",q,re.I) and req.mode in ("auto","data"):
        keys = []
        if re.search("中国|国内|我国",q) and re.search("通胀|CPI",q,re.I):
            keys.append("cn_cpi")
        if re.search("PPI",q,re.I) and "美国" not in q:
            keys.append("cn_ppi")
        if re.search("PMI|采购经理",q,re.I) and "美国" not in q:
            keys.append("cn_pmi")
        if re.search("美债|美国国债",q):
            keys.append("treasury")
        if re.search("美联储|FOMC|美国.*(?:通胀|CPI)",q,re.I):
            keys.append("macro")
        if keys:
            return dict(symbol="SH000300",mode="data",engine="tools",question=q,tools=keys,
                        steps=[TOOLS[k].title for k in keys],drill=0,note="宏观序列为全市场数据，沪深 300 仅作查询上下文。")
    if req.source!="auto" and (req.mode!="data" or len(req.tools)!=1 or req.tools[0] not in TOOLS or req.source not in TOOLS[req.tools[0]].sources):
        raise ValueError("指定来源需要选择一个匹配的数据集")
    if req.mode=="data" and req.tools==["weights"] and re.fullmatch("CSI[0-9]{6}",raw.upper()):
        return dict(symbol=raw.upper(),mode="data",engine="tools",question=q,tools=req.tools,
                    steps=[TOOLS["weights"].title],drill=0,note=TOOLS["weights"].note)
    symbol = normalize(raw,us=True) if re.fullmatch("[A-Za-z]{1,6}",raw) else resolve(raw)
    us = symbol.isalpha()
    if any(code != symbol[2:] and resolve(code) != symbol for code in found):
        raise ValueError("问题与所选代码不一致。多标的实验请在 RD 实验室选择股票池")
    fund = symbol.startswith(("SH5", "SZ15", "SZ16", "SZ18"))
    index = symbol.startswith(("SH000", "SZ399"))
    account = symbol.startswith("SH") and symbol[2:] in INDEX
    mode = req.mode
    if mode == "auto":
        if re.search("回测|因子|建模|训练|优化策略|策略优化|实验|验证策略", q):
            mode = "experiment"
        elif re.search("分析|为什么|原因|归因|调研|研究|解释|怎么看|风险|为何", q):
            mode = "analysis"
        else:
            mode = "data"
    if req.planner == "deepagents" and mode not in ("experiment","deep_research"):
        raise ValueError("使用 Deep Agents 请指定 deep_research 或 experiment 模式")
    base = dict(symbol=symbol, mode=mode, question=q)
    if us:
        if mode=="experiment" or set(req.tools)-{"us_daily"}:
            raise ValueError("当前美股标的支持日线调研，未接入美股实验与交易日历")
        if mode!="deep_research":
            return dict(**base,engine="tools",tools=["us_daily"],steps=["美股日线"],drill=0,
                        note=TOOLS["us_daily"].note)
    if mode == "deep_research":
        if set(req.tools) - TOOLS.keys():
            raise ValueError("工具不在目录内")
        return dict(**base, engine="deepagents", tools=list(dict.fromkeys(req.tools or (["us_daily"] if us else TOOLS))),
                    steps=["制定调查计划", "分派专业调查", "核对原始回执", "综合研究报告"],
                    note="调用模型。限定查询日期和工具，可下钻持仓和成分股，不启动训练或回测。")
    if mode == "experiment":
        if fund and not account:
            raise ValueError("该基金尚无已接入的模拟账户，请改用数据查询或分析")
        if index and symbol not in POOLS:
            raise ValueError("该指数没有已接入的成分池")
        gap = symbol == "SH588170" and bool(re.search("高开|竞价", q))
        scope = (dict(ticker=symbol[2:]) if account else
                 dict(market=POOLS[symbol]) if index else dict(symbols=[symbol]))
        investigation = "Deep Agents 规划与定向补查" if req.planner=="deepagents" else "RD 自主补查"
        return dict(**base, engine="rd", scope=scope, opening_gap=gap, rounds=req.rounds,planner=req.planner,
                    steps=["Trading 团队分析", investigation, "RD 假设生成", "编程、训练和回测", "实验反馈"],
                    note=("研究指数成分池。 " if index else "") +
                    ("588170 竞价专项。 " if gap else "") +
                    "调用模型，使用 RD 自身训练和验证窗口，页面查数日期不参与实验。")
    if mode == "analysis" and account and not req.tools:
        return dict(**base, engine="trading", steps=["行情和基金资料", "Trading 深度分析", "辩论与风险评审"],
                    note="调用模型，生成 ETF 深度报告。")
    choices = {
        "macro":"利率决议|美联储|通胀|CPI|FOMC|宏观事件","treasury":"美债|美国国债",
        "daily":"日线|行情|走势|涨跌|收盘", "local":"本地|Qlib", "minutes":"分时|分钟",
        "members":"成分|股票池", "nav":"净值", "holdings":"持仓|重仓",
        "fund_announcements" if fund else "disclosures":"公告",
        "news":"新闻|资讯", "income":"利润|营收|财报", "balance":"资产负债|财报",
        "cashflow":"现金流|财报",
    }
    keys = list(dict.fromkeys(req.tools or [k for k,v in choices.items() if re.search(v,q,re.I)]))
    if not req.tools:
        if (index or (fund and re.search("指数|跟踪|成分", q))) and "权重" in q:
            keys = [k for k in keys if k != "members"]
            keys.append("weights")
        if not index or "weights" in keys:
            if re.search("客户|供应商|上游|下游|产业链", q):
                keys.append("counterparties")
            if re.search("行业|产业链|同行",q):
                keys.append("industry")
            if re.search("主营|业务构成|产业链|产品收入",q):
                keys.append("business")
        domestic = re.search("国内|中国|我国",q)
        if domestic and not re.search("美国|美联储|FOMC",q,re.I) and "macro" in keys:
            keys.remove("macro")
        if domestic and re.search("通胀|CPI",q,re.I):
            keys.append("cn_cpi")
        if re.search("PPI",q,re.I) and (domestic or "美国" not in q):
            keys.append("cn_ppi")
        if re.search("PMI|采购经理",q,re.I) and (domestic or "美国" not in q):
            keys.append("cn_pmi")
        if "前复权" in q or "后复权" in q:
            keys = [k for k in keys if k!="daily"]
            keys.extend(k for word,k in (("前复权","qfq"),("后复权","hfq")) if word in q)
        if fund:
            if re.search("申购|赎回|申赎|规模|份额",q):
                keys.append("flows")
            if symbol.startswith(("SH5","SZ15")) and "份额" in q:
                keys.append("shares")
            if re.search("折价|溢价|折溢",q):
                keys.append("premium")
    if mode == "analysis" and not req.tools:
        keys = list(dict.fromkeys(["daily", *keys, *(
            ["holdings","nav"] if fund else ["members"] if symbol in POOLS else [] if index else ["disclosures","news"])]))
    if not keys:
        keys = ["daily"]
    if any(k not in TOOLS for k in keys):
        raise ValueError("不支持的工具")
    follow = []
    if fund or (index and "weights" in keys):
        follow = [k for k in keys if k in ("news","industry","business","counterparties","income","balance","cashflow")]
        if follow:
            parent = "weights" if "weights" in keys and "holdings" not in keys else "holdings"
            keys = list(dict.fromkeys(parent if k in follow else k for k in keys))
        elif mode=="analysis" and not req.tools:
            follow = ["news"]
    steps = [TOOLS[k].title for k in keys]
    if follow and req.depth:
        steps.append(f"前 {req.depth} 只沪深股票 · " + "、".join(TOOLS[k].title for k in follow))
    return dict(**base, engine="tools", tools=keys, steps=steps, follow=follow,
                drill=req.depth if follow else 0,
                note="程序查数和统计，不调用模型。仅展示可核对的观察，不判断因果。")
