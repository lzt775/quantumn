"""Shared capability directory. Role names are stable keys in archived research."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Specialist:
    name: str
    task: str
    trading: str
    fund_order: int
    stock_order: int | None
    deep: bool = True


SPECIALISTS = (
    Specialist("market", "比较行情、量价与指数。统一价格口径，说明缺失日期和可比样本。",
               "market_analyst_v2", 1, 0, True),
    Specialist("events", "调查新闻和公告，核对来源及时间顺序。区分历史覆盖不足与没有事件。",
               "news_analyst_v2", 2, 2, True),
    Specialist("filings", "核对持仓、净值、公司财务及公告。分清报告期、公告日和修订日。",
               "financials", 5, 1, True),
    Specialist("index", "区分跟踪指数、宽基与研究股票池，按共同日期比较，说明样本覆盖。","index", 3, 3),
    Specialist("sector", "沿持仓或成分下钻到行业、主营及客户供应商。区分匿名披露和已核实的主体关系。","sector", 4, 4),
    Specialist("sentiment", "用上涨家数、分母、市场广度或其他明确代理检验市场情绪，说明代表性限制。","sentiment", 6, 5),
    Specialist("fund", "核对基金价格和净值、份额与申赎。只比较同日同口径数据。","etf_analyst_v2", 0, None),
)


def analysts(fund, deep=True):
    if fund:
        roles = sorted(SPECIALISTS,key=lambda s:s.fund_order)
        return [s.trading for s in roles if deep or s.fund_order < 3]
    roles = sorted((s for s in SPECIALISTS if s.stock_order is not None),key=lambda s:s.stock_order)
    return ["fundamentals_analyst_v2" if s.name=="filings" else s.trading for s in roles]


def deep_specialists():
    from .professional import guidance
    return {s.name:s.task + guidance(s.trading, joint=False, datasets_only=True) for s in SPECIALISTS if s.deep}
