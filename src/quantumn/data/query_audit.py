"""Coverage, provenance and investigation options. No inferred publication timestamps."""
from .source_documents import EVENTS, register

SOURCES = {
    "tushare": "数据平台", "cninfo": "法定披露平台", "sse": "交易所", "szse": "交易所", "csindex": "指数编制机构",
    "fed": "央行", "treasury": "政府部门", "qlib": "本地数据集", "archive": "本地档案",
    "weight_archive": "本地归档", "eastmoney": "财经平台", "tencent": "财经平台",
    "sina": "财经平台", "ths": "财经平台", "wscn": "财经平台",
}


def enrich(root, result):
    tool, rows, symbol = result["tool"], result["rows"], result["symbol"]
    if tool in EVENTS:
        register(root, symbol, rows)
    days = {r["date"] for r in rows}
    missing = result["missing_dates"]
    attempts = result["attempts"] + result.get("daily_check_sources", [])
    for a in attempts:
        a["source_type"] = SOURCES.get(a["source"], "其他")
    quality = dict(observed_range=[min(days), max(days)] if days else None,
                   observed_dates=len(days), missing_dates=len(missing),
                   stale_sources=sorted({a["source"] for a in attempts if a.get("cache")=="stale"}),
                   failed_sources=sorted({a["source"] for a in attempts if "error" in a or a.get("errors")}),
                   time_basis="按数据日期回溯，不能证明决策时已取得")
    if "expected_dates" in result and result["expected_dates"]:
        quality.update(expected_dates=result["expected_dates"],
                       coverage_pct=round(100*(1-len(missing)/result["expected_dates"]), 2))
    if tool in EVENTS:
        quality.update(document_refs=sum("document_id" in r for r in rows),
                       corroborated_titles=sum(bool(r.get("alternates")) for r in rows),
                       time_basis="按来源发布时间回溯，日期级公告缺少日内时点，检索不保证穷尽")
    if "price_conflicts" in result:
        quality["conflicts"] = len(result["price_conflicts"])
    if tool in ("income", "balance", "cashflow"):
        quality["incomplete_statements"] = sum(bool(r.get("缺失核心字段")) for r in rows)
    suggestions = []
    def suggest(key, why, target=symbol):
        suggestions.append(dict(tool=key, symbol=target, reason=why))
    if tool == "news":
        suggest("disclosures", "按同一窗口核对公司公告，避免把转载时间当作首次披露")
    elif tool == "disclosures":
        suggest("news", "查看同期媒体报道，区分新增信息与重复转述")
    elif tool == "fund_announcements":
        suggest("holdings", "确认披露持仓后分公司核对事件")
    elif tool in ("income", "balance", "cashflow", "business", "counterparties"):
        suggest("disclosures", "按披露日查正式报告与修订公告，必要时将截止日延至报告期之后")
    elif tool in ("weights", "holdings", "members") and rows:
        latest = max(days)
        choices = sorted((r for r in rows if r["date"] == latest),
                         key=lambda r: float(r.get("weight_pct") or r.get("占净值比例") or 0), reverse=True)
        for row in choices:
            code = str(row.get("股票代码", "")).zfill(6)
            target = row.get("symbol") or (("SH" if code.startswith("6") else "SZ")+code)
            if target.startswith(("SH60","SH68","SZ00","SZ30")) and target!="SZ000000":
                suggest("disclosures", f"核查 {latest} 成分或持仓公司的公告", target)
            if len(suggestions)==3:
                break
    elif tool == "daily" and (missing or quality["conflicts"]):
        suggest("minutes", "核对相同日期的末根五分钟收盘与缺失时段")
    elif tool in ("shares","premium"):
        suggest("flows", "核对基金报告期申赎，避免用份额差代替净申购")
    result.update(data_quality=quality, followups=suggestions)
    return result
