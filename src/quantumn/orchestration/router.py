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
    tools: list[str] = Field(default_factory=list)
    planner: Literal["native","deepagents"] = "native"
    depth: int = Field(default=3, ge=0, le=10)


def resolve(code):
    code = code.strip().upper()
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
    found = re.findall(r"(?<![A-Za-z0-9])(?:SH|SZ)?\d{6}(?:\.(?:SH|SZ))?(?![A-Za-z0-9])", q.upper())
    symbol = resolve(req.symbol) if req.symbol.strip() else resolve(found[0] if found else "")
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
    if mode == "deep_research":
        if set(req.tools) - TOOLS.keys():
            raise ValueError("工具不在目录内")
        return dict(**base, engine="deepagents", tools=list(dict.fromkeys(req.tools or TOOLS)),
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
        if "前复权" in q or "后复权" in q:
            keys = [k for k in keys if k!="daily"]
            keys.extend(k for word,k in (("前复权","qfq"),("后复权","hfq")) if word in q)
        if fund:
            if re.search("申购|赎回|申赎|规模|份额",q):
                keys.append("flows")
            if symbol.startswith("SH") and "份额" in q:
                keys.append("shares")
    if mode == "analysis" and not req.tools:
        keys = list(dict.fromkeys(["daily", *keys, *(
            ["holdings","nav"] if fund else ["members"] if symbol in POOLS else [] if index else ["disclosures","news"])]))
    if not keys:
        keys = ["daily"]
    if any(k not in TOOLS for k in keys):
        raise ValueError("不支持的工具")
    if fund and "news" in keys:
        keys = list(dict.fromkeys("holdings" if k=="news" else k for k in keys))
    return dict(**base, engine="tools", tools=keys, steps=[TOOLS[k].title for k in keys],
                drill=req.depth if "holdings" in keys and (mode=="analysis" or "新闻" in q or "资讯" in q) else 0,
                note="程序查数和统计，不调用模型。仅展示可核对的观察，不判断因果。")
