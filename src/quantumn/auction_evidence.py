"""Compute dated opening-auction evidence from saved execution inputs."""
import json
from datetime import date
from math import isfinite
from pathlib import Path
from statistics import mean, median

from quantumn.data.etf_research import INDEX

AUCTION_FEATURE_TIMING = (
    "竞价快照第 T 行的 $auctionopen 是 T 日竞价开盘价，$gap = $auctionopen / $close - 1。"
    "$open、$high、$low、$close、$volume 和 $amount 均来自上一个完整交易日。"
    "因此下一行的 $open 与 T 日开盘可能数值相同。entry/exit 仅作历史标签。"
    "训练行情逐日表的 date 是竞价决策日，source_feature_date 是上一完整交易日；"
    "比较 $amount 与场内日成交额时按 source_feature_date 对齐。"
)


def auction_segments(provider, spec, day=None):
    start, end = spec["window"]
    if day is not None:
        day = date.fromisoformat(day).isoformat()
        if not start <= day <= end:
            raise ValueError("逐日成交核验超出训练窗口")
        start = end = day
    provider = Path(provider)
    if not (provider / "calendars/day.txt").is_file() or not (provider.parent / "gap_sessions.json").is_file():
        raise ValueError("缺少归档交易日历或分时成交记录")
    days = [d for d in (provider / "calendars/day.txt").read_text().splitlines() if start <= d <= end]
    sessions = json.loads((provider.parent / "gap_sessions.json").read_bytes())
    rows, missing = {}, []
    for d in days:
        session = sessions.get(d, {})
        quote = session.get("current", {}).get("quotes", {}).get(spec["symbol"][2:], {})
        prices = [session.get("auction_prior_close", quote.get("prior_close")), quote.get("open"),
                  session.get("second"), quote.get("close")]
        if not all(isinstance(p, (int, float)) and isfinite(p) and p > 0 for p in prices):
            missing.append(d)
            continue
        prior, opening, entry, close = prices
        rows[d] = dict(prior_close=prior, open=opening, entry=entry, close=close,
                       gap_pct=100*(opening/prior-1), before_pct=100*(entry/opening-1),
                       after_pct=100*(close/entry-1))
        if session.get("minute_source"):
            rows[d]["minute_source"] = session["minute_source"]
        if prior != quote.get("prior_close"):
            rows[d]["previous_raw_close"] = quote.get("prior_close")
    highs = [r for r in rows.values() if r["open"] > r["prior_close"]]
    summary = dict(window=[start, end], expected=len(days), aligned=len(rows), missing=missing, high_opens=len(highs),
                   down_then_up_days=sum(r["before_pct"] < 0 and r["after_pct"] > 0 for r in highs),
                   basis="当日开盘、第二根五分钟线开价（约09:35成交参考）、收盘使用场内原价。拆分日前收按当日份额口径换算。分段为毛收益率，单位%。",
                   feature_timing=AUCTION_FEATURE_TIMING)
    ticker = spec["symbol"][-6:]
    if ticker in INDEX:
        summary["tracking_index"] = f"{ticker} 跟踪指数 {INDEX[ticker]}"
    for key in ("before_pct", "after_pct"):
        values = [r[key] for r in highs]
        summary[key] = dict(mean=mean(values), median=median(values), down=sum(v<0 for v in values)) if values else None
    up = [d for d,r in rows.items() if r["gap_pct"] > 0 and r["after_pct"] > 0]
    down = [d for d,r in rows.items() if r["gap_pct"] > 0 and r["after_pct"] < 0]
    if up and down:
        a, b = min(((a,b) for a in up for b in down),
                   key=lambda pair: abs(rows[pair[0]]["gap_pct"] - rows[pair[1]]["gap_pct"]))
        summary["matched_examples"] = {d: rows[d] for d in (a,b)}
        summary["example_basis"] = "高开缺口最接近、成交后涨跌方向相反的两个训练日，仅作对照例，不用于估计胜率。"
    result = dict(source="gap_sessions.json", symbol=spec["symbol"], summary=summary, rows=rows)
    if not days:
        result["gap"] = "查询范围内没有归档交易日"
    return result
