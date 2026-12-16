"""Point-in-time evidence for ETF news and cross-market attribution."""
import csv
from datetime import datetime, time
from pathlib import Path
import re


def read_rows(path):
    if path.is_file():
        with path.open(encoding="utf-8-sig", newline="") as stream:
            yield from csv.DictReader(stream)


def attribution_events(outputs, ticker, start, cutoff):
    records = {}
    def add(family, category, stage, published, session, title, detail, source, **fields):
        stamp = datetime.fromisoformat(published).astimezone(cutoff.tzinfo)
        if stamp <= cutoff:
            key = family, stage, stamp
            records[key] = dict(family=family, category=category, stage=stage, published=stamp.isoformat(),
                                session=session, title=title, detail=detail, source=source, **fields)

    from .macro import archive as macro_archive
    for row in macro_archive():
        if row["category"] == "美国利率":
            day = datetime.strptime(row["source"].split("monetary")[-1][:8],"%Y%m%d").date()
            family,stage = "FOMC-"+day.isoformat(),"决议"
        else:
            family,stage = "CPI-"+row["title"].split()[1],"初值公布"
        add(family,row["category"],stage,row["published"],row["session"],row["title"],row["detail"],row["source"])
    archive = outputs / "etf_fomc"
    for r in read_rows(archive / "windows.csv"):
        if r["etf"] == ticker:
            day = r["us_date"]
            url = "https://www.federalreserve.gov/newsevents/pressreleases/monetary" + day.replace("-", "") + "a.htm"
            add("FOMC-" + day, "美国利率", "决议", r["announced_cn"], r["decision"], "美联储议息决议",
                f"目标区间上限 {r['upper_pct']}%，本次调整 {r['action_bp']} 个基点。", url)
    for filename in ("cpi_windows.csv", "cpi_yields.csv"):
        for r in read_rows(archive / filename):
            if r["etf"] == ticker:
                month = r.get("month") or r["reference_month"]
                add("CPI-" + month, "美国通胀", "初值公布", r["announced_cn"], r["decision"],
                    f"美国 {month} CPI", f"总体CPI季调环比 {r['actual_pct']}%。", r["actual_source"])
    for r in read_rows(outputs / "etf_policy_events/timeline.csv"):
        if r.get("family"):
            add(r["family"], "产业政策", r["stage"], r["published"], r["decision"], r["event"], "",
                r["source"], effective=r["effective"])
    for r in read_rows(Path(__file__).with_name("etf_attribution_events.csv")):
        if not r["tickers"] or ticker in r["tickers"].split():
            add(r["family"], r["category"], r["stage"], r["published"], r["session"], r["title"], r["detail"],
                r["source"], reference=r["reference"], effective=r["effective"])
    active = {e["family"] for e in records.values() if e["published"][:10] >= start}
    return sorted((dict(e, prior_context=e["published"][:10] < start) for e in records.values()
                   if e["family"] in active), key=lambda e: e["published"])


def attribution_facts(bundle):
    cutoff = datetime.fromisoformat(bundle["as_of"])
    day = cutoff.date().isoformat()
    returns = {c: dict(series) for c, series in bundle.get("peer_returns_pct", {}).items()}
    own = bundle["ticker"]
    returns[own] = {r["date"]: r["return_pct"] for r in bundle["prices"] if r.get("return_pct") is not None}
    for provider in ("tencent", "eastmoney"):
        for code in returns:
            for r in bundle.get("online", {}).get(provider + "/sh" + code, []):
                if r.get("return_pct") is not None:
                    returns[code].setdefault(r["date"], r["return_pct"])
    def changes(d):
        return {code: float(series[d]) for code, series in returns.items() if d in series}

    index = {r["date"]: r.get("changePct") for r in bundle["tracking_index"]}
    observations = {}
    for event in bundle.get("attribution_events", []):
        d = event["session"]
        if d and (d < day or (d == day and cutoff.time() >= time(15))) and changes(d):
            intraday = event["published"][:10] == d and time(9,30) <= datetime.fromisoformat(event["published"]).time() < time(15)
            observations[d] = dict(returns_pct=changes(d), index_pct=index.get(d), basis="全天收盘涨跌，含盘中消息之前的走势" if intraday else "全天收盘涨跌，同日对照")
    return {"as_of_day": day, "close_returns_pct": changes(day) if cutoff.time() >= time(15) else {},
            "event_sessions": observations}


def attribution_conflicts(text, bundle, role=None):
    """Check explicit same-day claims and claims inferring subscriptions from holding changes."""
    panel = bundle.get("verified_facts", {}).get("attribution", {})
    changes = panel.get("close_returns_pct", {})
    problems = []
    for clause in re.split(r"[。；;\n]", text):
        for code, change in changes.items():
            for codes, sign in re.findall(r"((?:\d{6}[、与和及，, ]*)+)(?:等(?:同类[/／或]相关|相关|同类)?ETF)?\s*(?:也|亦|均|皆|全部|当日|当日亦)*\s*(收红|收涨|收跌|收绿)", clause, re.I):
                if code in codes and ((sign in ("收红", "收涨") and change <= 0) or (sign in ("收跌", "收绿") and change >= 0)):
                    dates = re.findall(r"(?<!\d)(\d{1,2})[-月/](\d{1,2})(?:日)?", clause)
                    if dates and tuple(map(int, dates[-1])) != tuple(map(int,panel["as_of_day"][5:].split("-"))):
                        continue
                    if "当日" in clause or dates or "今日" in clause:
                        problems.append(f"{panel['as_of_day']} {code} 收盘涨跌为 {change:+.4f}%")
        for claim in re.finditer(r"(?:只能来自|只能由|唯一(?:来源|解释)是|必然来自)(?:投资者|基金|持续|连续|的)*净申购"
                                 r"|只能说明[^，,；。！？]{0,24}(?:有|发生|持续|连续)净申购"
                                 r"|(?:证明了|证实了)(?:存在|期间|发生|投资者|基金|持续|连续|的)*净申购", clause):
            fragment = clause[max(0, claim.start()-9):claim.end()]
            if not re.search(r"不能|无法|不可|不足以|并非|没有|未能|难以|不构成|不等于", fragment):
                problems.append(f"核实“{claim[0]}”：成分股增持只能确认持股变化，期间净申购另需独立证据")
    return list(dict.fromkeys(problems))


def missing_attribution(text, bundle, role):
    """Missing discussion is a coverage warning, distinct from a false statement."""
    problems = []
    if role in ("news_analyst_v2", "trader_v2", "research_manager_v2"):
        categories = {e["category"] for e in bundle.get("attribution_events", []) if not e["prior_context"]}
        for category, words in (("美国利率", r"FOMC|美联储|联储|联邦基金"), ("美国通胀", r"CPI|通胀"),
                                ("产业政策", r"政策|标准|公告|管制")):
            if category in categories and not re.search(words, text, re.I):
                problems.append(f"本角色需对照窗口内的{category}事件，说明可观察日期、证据或归因局限")
    return list(dict.fromkeys(problems))
