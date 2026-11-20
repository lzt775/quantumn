"""Freeze five-session research views and review them against dated ETF/index closes."""
from contextlib import closing
from datetime import datetime
import json
import re
import sqlite3
import subprocess

from quantumn.data.etf_research import INDEX, SHANGHAI, evidence
from quantumn.data.etf_research_facts import pct, price_breaks, price_series
from quantumn.data.etf_research_feeds import supplement


def event_terms(titles):
    terms = set()
    for title in titles:
        for word in re.findall(r"[\u4e00-\u9fff]+|[A-Za-z0-9]+", title):
            if word.isascii():
                if len(word) > 1:
                    terms.add(word.casefold())
            else:
                terms.update(word[i:i + 2] for i in range(len(word) - 1))
    return terms


def review_window(bundle, calendar):
    day = bundle["as_of"][:10]
    if not calendar.is_file():
        return {"gap": "缺交易日历"}
    sessions = [d for d in calendar.read_text().split() if d > day][:5]
    if len(sessions) < 5:
        return {"gap": "交易日历未覆盖第五个后续交易日"}
    return {"origin": day, "sessions": sessions, "due": sessions[-1], "benchmark": INDEX[bundle["ticker"]],
            "basis": "场内未复权价格与跟踪价格指数的同期涨幅差（百分点），跨报价单位异常时暂缓核验",
            "start_price": price_series(bundle).get(day),
            "start_index": next((float(r["close"]) for r in bundle["tracking_index"] if r["date"] == day), None)}


def freeze_views(db, run_id, created, bundle):
    db.execute("""CREATE TABLE IF NOT EXISTS etf_views (
        run_id TEXT, ticker TEXT, role TEXT, due TEXT, forward INTEGER, contract TEXT,
        outcome TEXT, checked_at TEXT, reflection TEXT, reflected_at TEXT,
        PRIMARY KEY(run_id,role))""")
    window = bundle.get("review_window", {})
    if "due" not in window:
        return
    forward = created < window["sessions"][0] + "T09:30:00+08:00"
    headlines = sorted(bundle.get("news", []), key=lambda n: datetime.fromisoformat(n["published"]), reverse=True)
    context = {"holdings": [h["stock"] for h in (bundle.get("disclosed_holdings") or {}).get("holdings", [])],
               "titles": [n["title"] for n in headlines[:20]]}
    for role, view in bundle.get("research_audit", {}).get("views", {}).items():
        db.execute("INSERT INTO etf_views(run_id,ticker,role,due,forward,contract) VALUES(?,?,?,?,?,?)",
                   (run_id, bundle["ticker"], role, window["due"], forward,
                    json.dumps({"window": window, "view": view, "context": context}, ensure_ascii=False)))


def outcome(window, view, bundle):
    dates = [window["origin"], *window["sessions"]]
    checks = {"due": window["due"], "benchmark": window["benchmark"]}
    if view["direction"] == "abstain":
        return dict(checks, status="abstain")
    prices = price_series(bundle)
    index = {r["date"]: float(r["close"]) for r in bundle["tracking_index"]}
    if not window["start_index"] or not window["start_price"]:
        return dict(checks, status="insufficient", reason="原始记录缺同日基准")
    prices[dates[0]] = window["start_price"]
    index[dates[0]] = window["start_index"]
    if not all(d in prices and d in index for d in dates):
        return dict(checks, status="insufficient", reason="ETF 或指数缺交易日", missing=[
            d for d in dates if d not in prices or d not in index])
    prices = {d: prices[d] for d in dates}
    if price_breaks(prices, bundle):
        return dict(checks, status="insufficient", reason="跨报价单位变化或收益口径异常")
    a, b = dates[0], dates[-1]
    excess = round(pct(prices[a], prices[b]) - pct(index[a], index[b]), 5)
    hit = (view["direction"] == "stronger" and excess > 0) or (view["direction"] == "weaker" and excess < 0)
    return dict(checks, status="hit" if hit else "miss", excess_pp=excess, end_price=prices[b], end_index=index[b],
                etf_pct=pct(prices[a], prices[b]), index_pct=pct(index[a], index[b]),
                observation_dates=dates, causal_claim="方向核验；事件因果与文字失效条件需单独复查")


def review_due(database, bundle, outputs, reflect=None):
    """Retry incomplete observations; only timely forecasts can become forward memories."""
    if not database.is_file():
        return []
    ticker, cutoff = bundle["ticker"], bundle["as_of"]
    with closing(sqlite3.connect(database, timeout=30)) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='etf_views'").fetchone():
            return []
        pending = db.execute("""SELECT * FROM etf_views WHERE ticker=? AND due<=? AND reflected_at IS NULL
            AND (outcome IS NULL OR json_extract(outcome,'$.status')!='abstain')
            ORDER BY due,run_id,role""", (ticker, cutoff[:10])).fetchall()
        observations, groups = {}, {}
        for row in pending:
            contract = json.loads(row["contract"])
            window, view = contract["window"], contract["view"]
            observed = json.loads(row["outcome"]) if row["outcome"] else {}
            if not observed and view["direction"] == "abstain":
                observed = {"status": "abstain", "due": window["due"]}
                with db:
                    db.execute("UPDATE etf_views SET outcome=?, checked_at=? WHERE run_id=? AND role=? AND outcome IS NULL",
                               (json.dumps(observed), datetime.now(SHANGHAI).isoformat(), row["run_id"], row["role"]))
            if observed.get("status") not in ("hit", "miss", "abstain"):
                key = window["origin"], window["due"]
                if key not in observations:
                    end = min(datetime.fromisoformat(key[1] + "T23:59:59.999999+08:00"), datetime.fromisoformat(cutoff))
                    past = evidence(outputs, ticker, key[0], end)
                    if bundle.get("online_enabled"):
                        supplement(past, ["tencent", "funddata"])
                    observations[key] = past
                observed = outcome(window, view, observations[key])
                with db:
                    db.execute("""UPDATE etf_views SET outcome=?,checked_at=? WHERE run_id=? AND role=?
                        AND (outcome IS NULL OR json_extract(outcome,'$.status')='insufficient')""",
                        (json.dumps(observed, ensure_ascii=False), datetime.now(SHANGHAI).isoformat(), row["run_id"], row["role"]))
            if observed["status"] in ("hit", "miss"):
                groups.setdefault(row["run_id"], []).append(dict(role=row["role"], contract=contract, outcome=observed))
        for run_id, cases in groups.items():
            if reflect is None:
                break
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='etf_research'").fetchone():
                origin = db.execute("SELECT reports FROM etf_research WHERE id=?", (run_id,)).fetchone()
                if origin:
                    reports = json.loads(origin[0])
                    for case in cases:
                        case["original_report"] = reports.get(case["role"], "")
            try:
                lessons = reflect(cases)
            except (ValueError, subprocess.CalledProcessError):
                bundle["gaps"].append(f"复盘 {run_id} 已核对收益，角色反思待重试")
                continue
            with db:
                for case in cases:
                    role = case["role"]
                    if isinstance(lessons.get(role), str) and lessons[role].strip():
                        db.execute("""UPDATE etf_views SET reflection=?,reflected_at=? WHERE run_id=?
                            AND role=? AND reflection IS NULL""", (lessons[role], datetime.now(SHANGHAI).isoformat(), run_id, role))
        rows = db.execute("""SELECT run_id,ticker,role,contract,outcome,reflection,reflected_at FROM etf_views
            WHERE forward=1 AND due<=? AND reflected_at<=? ORDER BY reflected_at DESC""", (cutoff[:10], cutoff))
        ranked = []
        current_holdings = {h["stock"] for h in (bundle.get("disclosed_holdings") or {}).get("holdings", [])}
        current_terms = event_terms([n["title"] for n in bundle.get("news", [])])
        for row in rows:
            contract = json.loads(row["contract"])
            context = contract.get("context", {})
            terms = event_terms(context.get("titles", []))
            overlap = terms & current_terms
            related = bool(current_holdings.intersection(context.get("holdings", [])))
            same = row["ticker"] == ticker
            if same or (related and len(overlap) >= 3):
                similarity = len(overlap) / max(1, len(terms | current_terms))
                ranked.append((int(same) + similarity, row, contract))
        memory, counts = [], {}
        for score, row, contract in sorted(ranked, key=lambda entry: entry[0], reverse=True):
            role = row["role"]
            if counts.get(role, 0) < 2:
                memory.append(dict(run_id=row["run_id"], ticker=row["ticker"], role=role, relevance=round(score, 4),
                                   view=contract["view"], outcome=json.loads(row["outcome"]), lesson=row["reflection"]))
                counts[role] = counts.get(role, 0) + 1
        return memory


def stored_reviews(database, run_id):
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='etf_views' AND type='table'").fetchone():
            return []
        return [dict(role=role, forward=bool(forward), contract=json.loads(contract),
                     outcome=json.loads(result) if result else None, reflection=lesson, checked_at=checked, reflected_at=reflected)
                for role, forward, contract, result, lesson, checked, reflected in db.execute(
                    "SELECT role,forward,contract,outcome,reflection,checked_at,reflected_at FROM etf_views "
                    "WHERE run_id=? ORDER BY role", (run_id,))]
