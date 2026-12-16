"""One query contract for Python, the CLI and the local dashboard."""
from dataclasses import dataclass, asdict
from datetime import date, datetime, timedelta
import json
import re
import subprocess

import requests

from quantumn.data.etf_sessions import SHANGHAI
from quantumn.data.provider_cache import CACHEABLE, retrieve
from quantumn.data.query_audit import enrich
from quantumn.data.research_sources import POOLS, calendar, fetch


@dataclass(frozen=True)
class Tool:
    title: str
    example: str
    sources: tuple[str, ...]
    note: str


TOOLS = {
    "weights": Tool("指数权重快照", "SH000300", ("csindex","weight_archive","tushare"), "中证公开文件及逐期归档，仅列区间内已有快照。支持 CSI950125 等指数或已映射 ETF。日期为权重日，无法证明当日可见。"),
    "counterparties": Tool("主要客户与供应商", "SH600900", ("ths",), "按报告期筛选，销售与采购分别统计。名称照录，未匹配证券代码，不代表报告期末已公开。"),
    "daily": Tool("日线行情", "SH600519", ("tencent", "sina", "eastmoney"), "在线不复权。自动模式按交易日补缺并核对开高低收，按腾讯、新浪、东财顺序保留首个值，差异单列。"),
    "us_daily": Tool("美股日线","NVDA",("sina",),"美元、不复权、美国交易日。不能把同日美国收盘价用于 A 股开盘决策。"),
    "industry": Tool("公司行业归属","SH688012",("cninfo",),"按截止日为每套分类标准保留最近一条变更。日期为变更日，不保证当时已披露或该标准仍在维护。"),
    "business": Tool("主营业务构成","SH688012",("eastmoney",),"按报告期筛选。行业、产品、地域为不同口径，不能跨类别求和，不能据此确认具体客户。"),
    "cn_cpi": Tool("中国 CPI","SH000300",("eastmoney",),"全国 CPI 同比及环比，按统计月末筛选，非发布日期。"),
    "cn_ppi": Tool("中国 PPI","SH000300",("eastmoney",),"工业品出厂价格指数及同比，按统计月末筛选，非发布日期。"),
    "cn_pmi": Tool("中国 PMI","SH000300",("eastmoney",),"制造业和非制造业 PMI，按统计月末筛选，非发布日期。"),
    "shares": Tool("沪深每日 ETF 份额","SZ159915",("sse","szse"),"上交所原值万份，深交所原值份。统一为份。交易所日表和基金报告期总份额可能不同。份额变化不能直接当作净申购。"),
    "premium": Tool("ETF 收盘折溢价","SZ159915",("paired",),"同日不复权收盘价 ÷ 单位净值减一，正值为溢价。净值事后披露，不是盘中可用信号。"),
    "flows": Tool("基金报告期申赎","SH510300",("eastmoney",),"按期间截止日筛选，单位为份。空值表示未披露，净申购为申购减赎回。无公告时点，仅供回溯。"),
    "qfq": Tool("前复权日线","SH600519",("tencent","eastmoney"),"按来源当前前复权口径回溯，不代表历史当时可见的成交价。"),
    "hfq": Tool("后复权日线","SZ000001",("tencent","eastmoney"),"按来源后复权口径，不能直接作为成交价格。"),
    "local": Tool("本地日线", "SZ000001", ("qlib",), "Qlib 快照原始字段，价格可能归一化，不能直接与不复权价拼接。"),
    "minutes": Tool("五分钟行情", "SH510300", ("wscn","sina"), "按上海时间的区间结束时刻标记。自动逐日选择覆盖较全的来源，每个完整交易日预期 48 根。"),
    "members": Tool("历史指数成分", "SH000300", ("qlib",), "按截止日取成分。支持沪深 300、中证 500、800 和 1000。"),
    "nav": Tool("基金单位净值", "SH510300", ("eastmoney",), "按净值归属日查询，非当日可见性证明。"),
    "fund_announcements": Tool("基金公告", "SH510300", ("eastmoney",), "按公告日期查询，缺少盘中发布时间。"),
    "holdings": Tool("基金股票持仓", "SH510300", ("eastmoney",), "按季度末筛选，季报可能只含前十；不能视为当时已公开。"),
    "disclosures": Tool("公司公告", "SH600519", ("cninfo","eastmoney"), "按公告日期检索，两渠道同日同标题合并，保留原文链接。"),
    "news": Tool("个股历史新闻", "SH688019", ("eastmoney","sina"), "合并近期与分页资讯，按链接及同日标题去重。属于关联线索，零条不代表没有事件。"),
    "macro": Tool("美国宏观事件", "SH000300", ("archive","fed","eastmoney"), "存档及美联储按北京时间。东财 CPI 非季调同比按公布日回溯，只有日期时从下个 A 股交易日观察。市场公共数据。"),
    "treasury": Tool("美国国债收益率", "SH000300", ("treasury",), "美国财政部 2 年及 10 年期收益率，按美国报价日记录，不能用作同日 A 股已知值。"),
    **{key: Tool(label, "SH600519", ("sina",), "按公告日期筛选，保留报告日和更新日期，可能含后续修订。")
       for key, label in (("income", "利润表"), ("balance", "资产负债表"), ("cashflow", "现金流量表"))},
}


def catalog():
    return [dict(id=k, cacheable=k in CACHEABLE or k in ("shares","premium","weights"), **asdict(v)) for k, v in TOOLS.items()]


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
    return enrich(root, _query(root, tool, symbol, start, end, source, refresh=refresh))


def _query(root, tool, symbol, start, end, source, *, refresh):
    if tool == "weights" and re.fullmatch(r"CSI[0-9]{6}", symbol.strip().upper()):
        symbol = symbol.strip().upper()
    else:
        symbol = normalize(symbol,us=tool=="us_daily")
    spec = TOOLS.get(tool)
    if not spec or (source != "auto" and source not in spec.sources):
        raise ValueError("工具或数据渠道不匹配")
    start, end = (date.fromisoformat(d).isoformat() for d in (start, end))
    if start > end:
        raise ValueError("开始日期不能晚于截止日")
    if tool == "weights":
        from quantumn.data.relationships import weight_history
        return weight_history(root, symbol, start, end, source, spec.note, refresh)
    if tool == "members" and symbol not in POOLS:
        raise ValueError("本地成分库支持 " + "、".join(POOLS))
    if tool == "shares":
        exchange = "sse" if symbol.startswith("SH5") else "szse" if symbol.startswith("SZ15") else None
        if not exchange or source not in ("auto",exchange):
            raise ValueError("请选择对应交易所，支持 SH5、SZ15 开头的 ETF")
        source = exchange
    if tool in ("qfq","hfq") and symbol.startswith(("SH000","SZ399")):
        raise ValueError("指数请查询原始日线")
    if tool in ("nav", "premium", "holdings", "fund_announcements","flows") and not symbol.startswith(("SH5", "SZ15", "SZ16", "SZ18")):
        raise ValueError("请使用沪深上市基金代码")
    if tool=="premium":
        return premium(root,symbol,start,end,refresh)
    if tool in ("disclosures", "income", "balance", "cashflow", "news","industry","business","counterparties") and not symbol.startswith(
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
    sessions = {}
    compared, conflicts = set(), []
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
                if tool in ("us_daily","business","counterparties","cn_cpi","cn_ppi","cn_pmi") and raw:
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
                rows = [r for r in raw if tool in ("members","industry") or left <= r["date"] <= right]
                if tool in ("daily","qfq","hfq"):
                    basis = "raw" if tool=="daily" else tool
                    rows = [dict(r,adjustment=basis) for r in rows]
                if tool == "daily":
                    seen = {r["date"]: r for r in records}
                    for row in rows:
                        prior = seen.get(row["date"])
                        if prior:
                            compared.add(row["date"])
                            delta = {k: [prior[k], row[k]] for k in ("open", "high", "low", "close")
                                     if k in prior and k in row and abs(prior[k]-row[k]) > 1e-6}
                            if delta:
                                conflicts.append(dict(date=row["date"], sources=[prior["provider"], provider],
                                                      differences=delta))
                    attempt["returned_count"] = len(rows)
                    rows = [r for r in rows if r["date"] not in seen]
                if tool=="minutes":
                    from quantumn.data.intraday import by_session
                    groups = by_session(rows)
                    for d, bars in groups.items():
                        if len(bars)>len(sessions.get(d,{})):
                            sessions[d]={k:dict(v,provider=provider) for k,v in bars.items()}
                    attempt["valid_bars"] = sum(map(len,groups.values()))
                elif adjusted:
                    if len(rows)>len(records):
                        records = [dict(r,provider=provider) for r in rows]
                else:
                    records.extend(dict(r, provider=provider) for r in rows)
                attempt.update(count=len(rows), status="success" if rows or attempt.get("returned_count") else "no_match")
            except (OSError, ValueError, TypeError, KeyError, IndexError, subprocess.TimeoutExpired) as exc:
                status = "unavailable"
                if isinstance(exc, requests.HTTPError) and exc.response is not None:
                    status = {403:"permission_denied", 401:"permission_denied", 429:"rate_limited"}.get(
                        exc.response.status_code, status)
                attempt.update(status=status, error=str(exc)[:240] or type(exc).__name__)
        if tool=="minutes":
            if expected and all(len(sessions.get(d,{}))==48 for d in expected):
                break
            continue
        if tool=="daily" and compared and (expected or {r["date"] for r in records}).issubset(compared):
            break
        if tool in ("news","macro","daily","disclosures"):
            continue
        if records and (tool not in ("daily","qfq","hfq") or not expected.difference(r["date"] for r in records)):
            break
    extra = {}
    if expected:
        extra["expected_dates"] = len(expected)
    if tool == "daily":
        extra.update(compared_dates=len(compared), price_conflicts=conflicts,
                     unchecked_dates=sorted({r["date"] for r in records}-compared))
        if conflicts:
            warnings.append(f"发现 {len(conflicts)} 组跨渠道价格差异，原值见 price_conflicts，使用前请核对。")
    if tool=="minutes":
        from quantumn.data.intraday import TIMES
        records = [row for bars in sessions.values() for row in bars.values()]
        gaps = {d:sorted(TIMES-bars.keys()) for d,bars in sessions.items() if len(bars)<48}
        extra["missing_bars"] = gaps
        if gaps:
            warnings.append(f"{len(gaps)} 个交易日缺少部分五分钟线，见 missing_bars")
        if records and source=="auto":
            daily = query(root,"daily",symbol,start,end,refresh=refresh)
            extra["daily_check_sources"] = daily["attempts"]
            extra["price_conflicts"] = daily["price_conflicts"]
            if daily["price_conflicts"]:
                warnings.append("用于对照的日线存在跨渠道价格差异，请核对原值。")
            prices = {r["date"]:r["close"] for r in daily["rows"]}
            checks = {}
            for day,bars in sessions.items():
                last = bars.get("15:00:00",{}).get("close")
                close = prices.get(day)
                if last is None or close is None or last!=close:
                    checks[day] = dict(last_bar=last,daily_close=close,
                                       difference=None if last is None or close is None else round(last-close,6))
            extra["close_discrepancies"] = checks
            if checks:
                warnings.append(f"{len(checks)} 日末根分钟线与日线收盘不同或无法核对，保留各自原值。")
            if any(a.get("cache")=="stale" for a in daily["attempts"]):
                warnings.append("用于对照的日线采用旧快照。")
    if tool in ("news", "disclosures", "fund_announcements"):
        from quantumn.data.news_history import unique_news
        records = list(unique_news(records))
        ranges = [r["returned_range"] for r in attempts if "returned_range" in r]
        if ranges:
            earliest = min(r[0] for r in ranges)
            outside = end < earliest
            if start < earliest:
                warnings.append(f"最早返回 {earliest}，历史起点覆盖不足")
    if tool=="macro":
        try:
            days = calendar(root, "day_future")
        except OSError:
            days = []
        combined = {}
        for r in records:
            key = (r["date"],r["title"])
            if r["provider"] == "eastmoney":
                if key in combined:
                    combined[key].update(cpi_yoy_pct=r["cpi_yoy_pct"], yoy_source=r["source"],
                                         reference_month=r["reference_month"])
                    continue
                r["session"] = next((day for day in days if day > r["date"]), None) if days and days[0]<=r["date"] else None
            combined[key] = r
        records = list(combined.values())
        holes = sorted({r["reference_month"] for r in records if "cpi_yoy_pct" in r and r["cpi_yoy_pct"] is None})
        if holes:
            warnings.append("缺少非季调 CPI 同比数值的统计月 " + "、".join(holes))
        if any(a.get("error") for a in attempts):
            warnings.append("宏观事件渠道未全部成功，请检查返回范围。")
        extra["missing_yoy_months"] = holes
    if tool in ("income","balance","cashflow") and any(r.get("缺失核心字段") for r in records):
        warnings.append("部分报表缺少核心字段，未填零，请核对报告类型及披露原文。")
    records.sort(key=lambda r: (r["date"], r.get("发布时间",r.get("time","")),r.get("报告期","")))
    if tool=="daily" and symbol.startswith(("SH5","SZ15","SZ16","SZ18")):
        for prev, row in zip(records,records[1:]):
            if abs(row["close"]/prev["close"]-1)>0.30:
                row["basis_warning"] = True
                warnings.append(f"{row['date']} 相邻收盘价变化超过 30%，请核对拆分或缺日，区间分析可查复权日线。")
    if tool == "counterparties" and records:
        extra["identity_counts"] = {kind: sum(r["identity"] == kind for r in records)
                                    for kind in ("列明名称", "匿名", "待核对")}
        if not extra["identity_counts"]["列明名称"]:
            warnings.append("该区间没有可明确识别的交易对手名称，仅供分析集中度。")
    if tool=="flows" and any(r["net_subscriptions"] is None for r in records):
        warnings.append("部分日期仅有规模，不含申赎明细。")
    missing = sorted(expected.difference(r["date"] for r in records))
    errors = [a for a in attempts if "error" in a]
    if missing:
        warnings.append(f"{len(missing)} 个交易日无记录，需核查停牌、上市日期或渠道覆盖")
    if tool in ("holdings","news","treasury","disclosures","daily") and errors:
        warnings.append("部分渠道或年度查询失败，请查看渠道记录")
    if records:
        status = "partial" if warnings else "success"
    elif len(errors) == len(attempts):
        status = errors[-1]["status"]
    else:
        status = "outside_coverage" if outside else "no_match"
    return dict(tool=tool, symbol=symbol, window=[start,end], status=status, attempts=attempts,
                obtained_at=datetime.now(SHANGHAI).isoformat(timespec="seconds"), note=spec.note,
                warnings=warnings, missing_dates=missing, count=len(records), rows=records,**extra)


def premium(root,symbol,start,end,refresh):
    prices = query(root,"daily",symbol,start,end,refresh=refresh)
    nav = query(root,"nav",symbol,start,end,refresh=refresh)
    closes = {r["date"]:r for r in prices["rows"]}
    values = {r["date"]:r for r in nav["rows"]}
    rows = []
    for d in sorted(closes.keys() & values.keys()):
        quote,unit = closes[d],values[d]
        rows.append(dict(date=d,premium_pct=round(100*(quote["close"]/unit["unit_nav"]-1),5),
                         close=quote["close"],unit_nav=unit["unit_nav"],provider=quote["provider"],
                         source=quote.get("source"),nav_source=unit.get("source")))
    missing = sorted(set(prices["missing_dates"]+nav["missing_dates"]) | (closes.keys() ^ values.keys()))
    warnings = list(dict.fromkeys(prices["warnings"]+nav["warnings"]))
    if missing:
        warnings.append(f"{len(missing)} 日无法同日配对，不用前一日净值填补。")
    status = "partial" if warnings else "success"
    if not rows:
        status = next((p["status"] for p in (prices,nav) if not p["rows"]),"no_match")
    return dict(tool="premium",symbol=symbol,window=[start,end],status=status,
                attempts=[dict(a,series=p["tool"]) for p in (prices,nav) for a in p["attempts"]],
                obtained_at=nav["obtained_at"],note=TOOLS["premium"].note,warnings=warnings,
                price_conflicts=prices["price_conflicts"],
                missing_dates=missing,missing_nav=sorted(closes.keys()-values.keys()),
                missing_close=sorted(values.keys()-closes.keys()),count=len(rows),rows=rows)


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
