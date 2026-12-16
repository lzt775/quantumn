"""Shared capability directory. Role names are stable keys in archived research."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Specialist:
    name: str
    task: str
    trading: str
    fund_order: int
    stock_order: int | None
    deep: bool = False


SPECIALISTS = (
    Specialist("market", "比较行情、量价与指数。统一价格口径，说明缺失日期和可比样本。",
               "market_analyst_v2", 1, 0, True),
    Specialist("events", "调查新闻和公告，核对来源及时间顺序。区分历史覆盖不足与没有事件。",
               "news_analyst_v2", 2, 2, True),
    Specialist("filings", "核对持仓、净值、公司财务及公告。分清报告期、公告日和修订日。",
               "financials", 5, 1, True),
    Specialist("index", "核对成分与样本覆盖。","index", 3, 3),
    Specialist("sector", "核对行业对照与持仓暴露。","sector", 4, 4),
    Specialist("sentiment", "核对情绪及市场广度。","sentiment", 6, 5),
    Specialist("fund", "核对基金产品、净值与跟踪偏差。","etf_analyst_v2", 0, None),
)


def analysts(fund, deep=True):
    if fund:
        roles = sorted(SPECIALISTS,key=lambda s:s.fund_order)
        return [s.trading for s in roles if deep or s.fund_order < 3]
    roles = sorted((s for s in SPECIALISTS if s.stock_order is not None),key=lambda s:s.stock_order)
    return ["fundamentals_analyst_v2" if s.name=="filings" else s.trading for s in roles]


def deep_specialists():
    return {s.name:s.task for s in SPECIALISTS if s.deep}
