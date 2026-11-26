"""Freeze citeable TradingAgents research that existed at proposal time."""
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
import json
import sqlite3
import os
from pathlib import Path
import subprocess


SHANGHAI = timezone(timedelta(hours=8))
DEFAULT_DB = "etf_research/reports.sqlite3"
TICKERS = ("588170", "588060", "515050")


def refresh_snapshot(database, tickers, python, fork, now=None):
    """Reuse a completed report for the latest closed exchange session, or build it."""
    from filelock import FileLock
    root = Path(__file__).resolve().parents[1]
    now = now or datetime.now(SHANGHAI)
    closed_by = now.date() - timedelta(days=now.time() < time(15))
    calendar = root / "qlib_data/cn_data_2026-11-16/calendars/day_future.txt"
    sessions = calendar.read_text().splitlines()
    if not sessions or closed_by.isoformat() > sessions[-1]:
        raise ValueError("交易日历未覆盖当前日期，请更新交易日历")
    day = max(d for d in sessions if d <= closed_by.isoformat())
    database.parent.mkdir(parents=True, exist_ok=True)
    for ticker in tickers:
        with FileLock(str(database.parent / f"{ticker}_{day}.lock")):
            existing = snapshot(database, datetime.now(SHANGHAI), start=day, tickers=(ticker,))
            if existing["reports"]:
                continue
            cmd = [str(python), str(root / "scripts/research_etf.py"), ticker, "--mode", "deep", "--date", day,
                   "--outputs", str(database.parent.parent), "--fork", str(fork)]
            for feed in ("tencent", "funddata", "eastmoney", "baostock"):
                cmd.extend(["--feed", feed])
            proc = subprocess.run(cmd, cwd=root, env=dict(os.environ, PYTHONUTF8="1", ETF_RESEARCH_PYTHON=str(python)),
                                  stdin=subprocess.DEVNULL)
            if proc.returncode:
                raise ValueError(f"{ticker} 的 {day} Trading 报告更新失败，请检查当日行情和模型服务")
    result = snapshot(database, datetime.now(SHANGHAI), start=day, tickers=tickers)
    if result["missing_etfs"]:
        raise ValueError(f"{day} 报告仍缺少 " + "、".join(result["missing_etfs"]))
    return result


def end_of_day(day):
    return datetime.combine(date.fromisoformat(day), time.max, SHANGHAI)


def timestamp(value):
    try:
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.utcoffset() is not None else None
    except (ValueError, TypeError):
        return None


def eligible_evidence(db, ticker, cutoff, modes, start=None):
    candidates = []
    for rid, as_of, created, mode in db.execute(
        "SELECT id,as_of,created_at,mode FROM etf_research WHERE ticker=?", (ticker,)
    ):
        as_at, finished = timestamp(as_of), timestamp(created)
        if mode in modes and as_at and finished and max(as_at, finished) <= cutoff:
            if start is None or as_at.astimezone(SHANGHAI).date() >= date.fromisoformat(start):
                candidates.append((as_at, finished, rid, mode))
    for as_at, finished, rid, mode in sorted(candidates, reverse=True):
        raw, sections = db.execute("SELECT evidence,reports FROM etf_research WHERE id=?", (rid,)).fetchone()
        bundle = json.loads(raw)
        if not bundle.get("replay_of"):
            yield as_at, finished, rid, mode, bundle, json.loads(sections or "{}")


def snapshot(database, cutoff, start=None, tickers=TICKERS):
    """One latest original report per ETF. Never read later review labels or outcomes."""
    if cutoff.utcoffset() is None:
        raise ValueError("研究截止必须包含时区")
    records, items = [], []
    result = dict(cutoff=cutoff.isoformat(), reports=records, items=items, missing_etfs=list(tickers))
    if not database.is_file():
        return result
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='etf_research'").fetchone():
            return result
        for ticker in tickers:
            for as_at, finished, rid, mode, bundle, sections in eligible_evidence(
                    db, ticker, cutoff, ("daily", "deep"), start):
                if not sections:
                    continue
                excerpts = []
                for role in ("research_manager_v2", "market_analyst_v2", "sector", "news_analyst_v2", "risk_manager_v2", "trader_v2"):
                    prose = sections.get(role)
                    if isinstance(prose, str) and prose.strip():
                        excerpts.append(dict(id=f"{rid}/{role}", kind="分析意见", ticker=ticker,
                                             text=prose.strip()[:500]))
                if not excerpts:
                    continue
                items.extend(excerpts)
                events = (bundle.get("event_capture") or {}).get("entries", [])
                facts = []
                for i, event in enumerate(events):
                    published, obtained = timestamp(event.get("published")), timestamp(event.get("obtained_by"))
                    if (event.get("status") == "已登记事实" and event.get("source") and event.get("title")
                            and published and obtained and published <= min(as_at, obtained) and obtained <= finished):
                        facts.append((published, i, event))
                for _, i, event in sorted(facts, reverse=True)[:4]:
                    items.append(dict(id=f"{rid}/event/{i}", kind="已登记事实", ticker=ticker,
                                      **{k: event[k] for k in ("title", "published", "obtained_by", "source")}))
                records.append(dict(id=rid, ticker=ticker, as_of=as_at.isoformat(), completed_at=finished.isoformat(),
                                    mode=mode, gaps=(bundle.get("gaps") or [])[:4]))
                result["missing_etfs"].remove(ticker)
                break
    return result
