"""One query contract for Python, the CLI and the local dashboard."""
from dataclasses import dataclass, asdict
from datetime import date, datetime, timedelta
import json
import re
import subprocess

import requests

from quantumn.data.etf_sessions import SHANGHAI
from quantumn.data.provider_cache import CACHEABLE, retrieve
from quantumn.data.research_sources import POOLS, calendar, fetch


@dataclass(frozen=True)
class Tool:
    title: str
    example: str
    sources: tuple[str, ...]
    note: str


TOOLS = {
    "daily": Tool("日线行情", "SH600519", ("tencent", "eastmoney"), "在线不复权；自动模式按交易日补缺。"),
    "us_daily": Tool("美股日线","NVDA",("sina",),"美元、不复权、美国交易日。不能把同日美国收盘价用于 A 股开盘决策。"),
    "industry": Tool("公司行业归属","SH688012",("cninfo",),"按截止日为每套分类标准保留最近一条变更。日期为变更日，不保证当时已披露或该标准仍在维护。"),
    "business": Tool("主营业务构成","SH688012",("eastmoney",),"按报告期筛选。行业、产品、地域为不同口径，不能跨类别求和，不能据此确认具体客户。"),
    "cn_cpi": Tool("中国 CPI","SH000300",("eastmoney",),"全国 CPI 同比及环比，按统计月末筛选，非发布日期。"),
    "cn_ppi": Tool("中国 PPI","SH000300",("eastmoney",),"工业品出厂价格指数及同比，按统计月末筛选，非发布日期。"),
    "cn_pmi": Tool("中国 PMI","SH000300",("eastmoney",),"制造业和非制造业 PMI，按统计月末筛选，非发布日期。"),
    "shares": Tool("上交所每日 ETF 份额","SH510300",("sse",),"原值为万份，换算为份后可能有舍入差。按交易日缓存全市场快照。份额变化可能包含拆分，不能直接当作净申购。"),
    "flows": Tool("基金报告期申赎","SH510300",("eastmoney",),"按期间截止日筛选，单位为份。空值表示未披露，净申购为申购减赎回。无公告时点，仅供回溯。"),
    "qfq": Tool("前复权日线","SH600519",("tencent","eastmoney"),"按来源当前前复权口径回溯，不代表历史当时可见的成交价。"),
    "hfq": Tool("后复权日线","SZ000001",("tencent","eastmoney"),"按来源后复权口径，不能直接作为成交价格。"),
    "local": Tool("本地日线", "SZ000001", ("qlib",), "Qlib 快照原始字段，价格可能归一化，不能直接与不复权价拼接。"),
    "minutes": Tool("五分钟行情", "SH510300", ("sina",), "近期最多 5000 根，按上海时间筛选。"),
    "members": Tool("历史指数成分", "SH000300", ("qlib",), "按截止日取成分。支持沪深 300、中证 500、800 和 1000。"),
    "nav": Tool("基金单位净值", "SH510300", ("eastmoney",), "按净值归属日查询，非当日可见性证明。"),
    "fund_announcements": Tool("基金公告", "SH510300", ("eastmoney",), "按公告日期查询，缺少盘中发布时间。"),
    "holdings": Tool("基金股票持仓", "SH510300", ("eastmoney",), "按季度末筛选，季报可能只含前十；不能视为当时已公开。"),
    "disclosures": Tool("公司公告", "SH600519", ("cninfo",), "按公告日期检索，包含原文链接。"),
    "news": Tool("个股历史新闻", "SH688019", ("eastmoney","sina"), "合并近期与分页资讯，按链接及同日标题去重。属于关联线索，零条不代表没有事件。"),
    "macro": Tool("美国宏观事件", "SH000300", ("archive","fed"), "按北京时间查询。存档覆盖部分 CPI 和 FOMC，自动模式在线补查美联储决议。市场公共数据，代码仅作研究上下文。"),
    "treasury": Tool("美国国债收益率", "SH000300", ("treasury",), "美国财政部 2 年及 10 年期收益率，按美国报价日记录，不能用作同日 A 股已知值。"),
    **{key: Tool(label, "SH600519", ("sina",), "按公告日期筛选，保留报告日和更新日期，可能含后续修订。")
       for key, label in (("income", "利润表"), ("balance", "资产负债表"), ("cashflow", "现金流量表"))},
}


def catalog():
    return [dict(id=k, cacheable=k in CACHEABLE or k=="shares", **asdict(v)) for k, v in TOOLS.items()]


def normalize(value, *, us=False):
    code = value.strip().upper()
    if us:
        code = code.removeprefix("US.")
        if not re.fullmatch("[A-Z]{1,6}",code):
            raise ValueError("美股代码示例 NVDA 或 US.ASML")
        return code
    match = re.fullmatch(r"(\d{6})\.(SH|SZ)", code)
    if match:
        code = match[2] + match[1]
    if not re.fullmatch(r"(SH|SZ)\d{6}", code):
        raise ValueError("请带交易所，例如 SH000001 或 000001.SZ")
    return code


def query(root, tool, symbol, start, end, source="auto", *, refresh=False):
    symbol = normalize(symbol,us=tool=="us_daily")
    spec = TOOLS.get(tool)
    if not spec or (source != "auto" and source not in spec.sources):
        raise ValueError("工具或数据渠道不匹配")
    start, end = (date.fromisoformat(d).isoformat() for d in (start, end))
    if start > end:
        raise ValueError("开始日期不能晚于截止日")
    if tool == "members" and symbol not in POOLS:
        raise ValueError("本地成分库支持 " + "、".join(POOLS))
    if tool == "shares" and not symbol.startswith("SH5"):
        raise ValueError("该每日份额渠道仅覆盖上交所 ETF，深市基金可查报告期申赎")
    if tool in ("qfq","hfq") and symbol.startswith(("SH000","SZ399")):
        raise ValueError("指数请查询原始日线")
    if tool in ("nav", "holdings", "fund_announcements","flows") and not symbol.startswith(("SH5", "SZ15", "SZ16", "SZ18")):
        raise ValueError("请使用沪深上市基金代码")
    if tool in ("disclosures", "income", "balance", "cashflow", "news","industry","business") and not symbol.startswith(
            ("SH60", "SH68", "SZ00", "SZ30")):
        raise ValueError("请使用沪深 A 股代码")
    warnings, attempts, records = [], [], []
    expected = set()
    if tool in ("local", "daily", "minutes", "nav","qfq","hfq","shares"):
        try:
            days = calendar(root, "day_future")
            expected = {d for d in days if start <= d <= end}
            if start < days[0] or end > days[-1]:
                warnings.append("交易日历未完整覆盖请求区间")
        except (OSError, IndexError):
            warnings.append("缺交易日历，未检查缺日")
    windows = [(start, end)]
    if tool in ("holdings","treasury"):
        windows = [(max(start, f"{y}-01-01"), min(end, f"{y}-12-31"))
                   for y in range(int(start[:4]), int(end[:4]) + 1)]
    outside = False
    adjusted = tool in ("qfq","hfq")
    for provider in spec.sources if source == "auto" else (source,):
        for left, right in windows:
            attempt = dict(source=provider, window=[left, right])
            attempts.append(attempt)
            try:
                if provider == "fed":
                    from quantumn.data.macro import fed_dates, fed_statement
                    days = fed_dates()
                    known = {r["source"] for r in records}
                    raw = []
                    for day in days:
                        if not date.fromisoformat(left)-timedelta(days=1) <= day <= date.fromisoformat(right):
                            continue
                        if any(url.endswith(f"monetary{day:%Y%m%d}a.htm") for url in known):
                            continue
                        try:
                            statement = fed_statement(day)
                            sessions = calendar(root,"day_future")
                            statement["session"] = next((d for d in sessions if d>=statement["date"]),None)
                            raw.append(statement)
                        except (OSError,ValueError) as exc:
                            attempt.setdefault("errors",{})[day.isoformat()] = type(exc).__name__
                            warnings.append(f"{day} 决议未能核对原文")
                elif tool == "shares":
                    from quantumn.data.fund_capital import daily_shares
                    raw,errors = daily_shares(root,symbol,sorted(expected),refresh)
                    if errors:
                        attempt["errors"] = errors
                else:
                    raw = retrieve(root,tool,symbol,left,right,provider,
                                   lambda:fetch(root,tool,symbol,left,right,provider),attempt,refresh)
                    if attempt.get("cache")=="stale":
                        warnings.append("渠道更新失败，使用上次快照，取得时间见渠道记录")
                if tool=="industry":
                    latest = {}
                    for row in sorted(raw,key=lambda r:r["date"]):
                        if row["date"]<=right:
                            latest[row["分类标准编码"]] = row
                    raw = list(latest.values())
                if tool in ("us_daily","business","cn_cpi","cn_ppi","cn_pmi") and raw:
                    first,last = min(r["date"] for r in raw),max(r["date"] for r in raw)
                    attempt["returned_range"] = [first,last]
                    outside = right < first or left > last
                if raw and tool == "flows":
                    attempt["returned_range"] = [min(r["date"] for r in raw),max(r["date"] for r in raw)]
                    outside = right < attempt["returned_range"][0]
                if provider == "qlib":
                    days = calendar(root)
                    attempt["available"] = [days[0], days[-1]]
                    outside = end < days[0] or (end if tool == "members" else start) > days[-1]
                if raw and tool in ("news", "minutes"):
                    first, last = min(r["date"] for r in raw), max(r["date"] for r in raw)
                    attempt["returned_range"] = [first, last]
                    outside = right < first
                    if left < first and tool=="minutes":
                        warnings.append("渠道仅返回近期样本，起始日覆盖不足")
                rows = [r for r in raw if tool in ("members","industry") or left <= r["date"] <= right]
                if tool in ("daily","qfq","hfq"):
                    basis = "raw" if tool=="daily" else tool
                    rows = [dict(r,adjustment=basis) for r in rows]
                if tool == "daily":
                    seen = {r["date"] for r in records}
                    rows = [r for r in rows if r["date"] not in seen]
                if adjusted:
                    if len(rows)>len(records):
                        records = [dict(r,provider=provider) for r in rows]
                else:
                    records.extend(dict(r, provider=provider) for r in rows)
                attempt.update(count=len(rows), status="success" if rows else "no_match")
            except (OSError, ValueError, TypeError, KeyError, IndexError, subprocess.TimeoutExpired) as exc:
                status = "unavailable"
                if isinstance(exc, requests.HTTPError) and exc.response is not None:
                    status = {403:"permission_denied", 401:"permission_denied", 429:"rate_limited"}.get(
                        exc.response.status_code, status)
                attempt.update(status=status, error=str(exc)[:240])
        if tool in ("news","macro"):
            continue
        if records and (tool not in ("daily","qfq","hfq") or not expected.difference(r["date"] for r in records)):
            break
    if tool=="news":
        from quantumn.data.news_history import unique_news
        records = list(unique_news(records))
        ranges = [r["returned_range"] for r in attempts if "returned_range" in r]
        if ranges:
            earliest = min(r[0] for r in ranges)
            outside = end < earliest
            if start < earliest:
                warnings.append(f"最早返回 {earliest}，历史起点覆盖不足")
    if tool=="macro":
        warnings.append("事件日历为部分覆盖，CPI 未联网补齐，不保证每个发布期都有记录。")
    if tool in ("income","balance","cashflow") and any(r.get("缺失核心字段") for r in records):
        warnings.append("部分报表缺少核心字段，未填零，请核对报告类型及披露原文。")
    records.sort(key=lambda r: (r["date"], r.get("发布时间",r.get("time","")),r.get("报告期","")))
    if tool=="daily" and symbol.startswith(("SH5","SZ15","SZ16","SZ18")):
        for prev, row in zip(records,records[1:]):
            if abs(row["close"]/prev["close"]-1)>0.30:
                row["basis_warning"] = True
                warnings.append(f"{row['date']} 相邻收盘价变化超过 30%，请核对拆分或缺日，区间分析可查复权日线。")
    if tool=="flows" and any(r["net_subscriptions"] is None for r in records):
        warnings.append("部分日期仅有规模，不含申赎明细。")
    missing = sorted(expected.difference(r["date"] for r in records))
    errors = [a for a in attempts if "error" in a]
    if missing:
        warnings.append(f"{len(missing)} 个交易日无记录，需核查停牌、上市日期或渠道覆盖")
    if tool in ("holdings","news","treasury") and errors:
        warnings.append("部分渠道或年度查询失败，请查看渠道记录")
    if records:
        status = "partial" if warnings else "success"
    elif len(errors) == len(attempts):
        status = errors[-1]["status"]
    else:
        status = "outside_coverage" if outside else "no_match"
    return dict(tool=tool, symbol=symbol, window=[start,end], status=status, attempts=attempts,
                obtained_at=datetime.now(SHANGHAI).isoformat(timespec="seconds"), note=spec.note,
                warnings=warnings, missing_dates=missing, count=len(records), rows=records)


def main():
    import argparse
    from quantumn.config import load_config
    from quantumn.runtime import ROOT
    parser = argparse.ArgumentParser()
    parser.add_argument("tool", choices=TOOLS)
    for arg in ("symbol", "start", "end"):
        parser.add_argument(arg)
    parser.add_argument("--source", default="auto")
    parser.add_argument("--refresh",action="store_true",help="跳过本地缓存，重新获取来源数据")
    args = parser.parse_args()
    result = query(load_config(ROOT / "configs/research.toml").data_dir, **vars(args))
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
