"""Point-in-time market context shared by qutumn and TradingAgents research tools."""
from bisect import bisect_left, bisect_right
from contextlib import closing
from datetime import date, datetime, timezone
import math
from pathlib import Path
import sqlite3
import tomllib

import numpy as np

from quantumn.data.binary_quotes import read_binary_slice
from quantumn.data.etf_research import ARCHIVE, rows
from quantumn.data.etf_research_market import market_history


BENCHMARKS = {"sh000300": "沪深300", "sh000905": "中证500"}
BREADTH_BASIS = "沪深300当日成分股中，连续20个交易日有有效收盘和正成交量、收盘高于自身20日均线的比例"


def _qlib_breadth(directory, day, stop):
    members_file = directory / "instruments/csi300.txt"
    if stop < 20 or not members_file.is_file():
        return None
    members = set()
    for line in members_file.read_text().splitlines():
        fields = line.split()
        if len(fields) == 3 and fields[1] <= day <= fields[2]:
            members.add(fields[0])
    above = valid = 0
    for symbol in members:
        try:
            prices, volume = (read_binary_slice(directory, symbol, field, stop - 20, stop)
                              for field in ("close", "volume"))
        except (OSError, ValueError):
            continue
        if np.isfinite(prices).all() and np.isfinite(volume).all() and (prices > 0).all() and (volume > 0).all():
            valid += 1
            above += int(prices[-1] > prices.mean())
    if not valid or valid < .95 * len(members):
        return None
    return dict(date=day, members=len(members), valid=valid, above=above, percent=round(100 * above / valid, 4),
                basis=BREADTH_BASIS, source=f"Qlib {directory.name}/csi300 日期成分、20日收盘及成交量")


def archived_breadth_series(outputs, start, day, *, config=None, limit=None):
    archive = Path(outputs) / ARCHIVE / "etf_core_cash_20261118/breadth/breadth.csv"
    daily = {}
    for row in rows(archive):
        if not start <= row["date"] <= day:
            continue
        try:
            members, valid, above = (int(row[k]) for k in ("members", "valid", "above"))
            if not (0 <= above <= valid <= members and valid > 0):
                continue
            if not math.isclose(above / valid, float(row["breadth"]), abs_tol=1e-6):
                continue
        except (ValueError, KeyError, TypeError):
            continue
        daily[row["date"]] = dict(date=row["date"], members=members, valid=valid, above=above,
                                  percent=round(100 * above / valid, 4))
    sources = [str(archive)] if daily else []
    if config:
        directory = config.parent.parent / tomllib.loads(config.read_text(encoding="utf-8"))["paths"]["data_dir"]
        calendar = directory / "calendars/day.txt"
        if calendar.is_file():
            dates = calendar.read_text().split()
            lo, hi = bisect_left(dates, start), bisect_right(dates, day)
            if limit:
                lo = max(lo, hi - limit)
            for i in range(lo, hi):
                if dates[i] not in daily:
                    row = _qlib_breadth(directory, dates[i], i + 1)
                    if row:
                        daily[dates[i]] = row
                        if row["source"] not in sources:
                            sources.append(row["source"])
    return " / ".join(sources) or str(archive), [daily[d] for d in sorted(daily)]


def archived_market_context(outputs, config, start, day):
    result = {"indexes": {}, "breadth": None}
    archive, daily = archived_breadth_series(outputs, start, day)
    if daily:
        latest = daily[-1]
        result["breadth"] = dict(latest, basis=BREADTH_BASIS, source=archive, requested_date=day,
                                 status="截至查询日" if latest["date"] == day else "仅有较早数据")
    settings = tomllib.loads(config.read_text(encoding="utf-8"))["paths"]
    directory = config.parent.parent / settings["data_dir"]
    calendar = directory / "calendars/day.txt"
    if calendar.is_file():
        days = calendar.read_text().split()
        lo, hi = bisect_left(days, start), bisect_right(days, day)
        if lo < hi and (not result["breadth"] or result["breadth"]["date"] < days[hi - 1]):
            calc = _qlib_breadth(directory, days[hi - 1], hi)
            if calc:
                result["breadth"] = dict(calc, requested_date=day, status="截至查询日" if calc["date"] == day else "仅有较早数据")
        for symbol in BENCHMARKS:
            if lo >= hi or not (directory / "features" / symbol / "close.day.bin").is_file():
                continue
            try:
                closes = read_binary_slice(directory, symbol, "close", lo, hi)
            except (OSError, ValueError):
                continue
            result["indexes"][symbol] = dict(source=f"Qlib {directory.name}/{symbol}/close", unit="归一化收盘价，仅比较区间涨跌",
                rows=[{"date": d, "close": float(c)} for d, c in zip(days[lo:hi], closes) if math.isfinite(c) and c > 0])
    return result


def _summary(series, day):
    first, last = series[0], series[-1]
    return dict(first_date=first["date"], latest_date=last["date"], requested_date=day,
                status="截至查询日" if last["date"] == day else "仅有较早数据",
                observations=len(series), change_pct=round(100 * (last["close"] / first["close"] - 1), 4)
                if len(series) > 1 else None)


def index_context(bundle, count):
    start, day = bundle["start"], bundle["as_of"][:10]
    archive = bundle.get("market_context", {}).get("indexes", {})
    results, gaps = [], []
    for symbol, name in BENCHMARKS.items():
        points = {}
        for provider in ("tencent", "eastmoney"):
            for row in bundle.get("online", {}).get(f"{provider}/{symbol}", []):
                if start <= row["date"] <= day and math.isfinite(float(row["close"])) and float(row["close"]) > 0:
                    points.setdefault(row["date"], (float(row["close"]), provider))
        for provider in ("tencent", "eastmoney"):
            if bundle.get("online_enabled") and day not in points:
                try:
                    for row in market_history(symbol, start, day, provider):
                        points.setdefault(row["date"], (row["close"], provider))
                except (ValueError, OSError, KeyError, TypeError, IndexError):
                    gaps.append(f"{provider}/{symbol} 未取得查询日行情")
        raw = [{"date": d, "close": v} for d, (v, _) in sorted(points.items())][-count:]
        local = archive.get(symbol, {})
        qlib = [r for r in local.get("rows", []) if start <= r["date"] <= day][-count:]
        if raw and (not qlib or raw[-1]["date"] >= qlib[-1]["date"]):
            provider_names = sorted({points[r["date"]][1] for r in raw})
            results.append(dict(symbol=symbol, name=name, source=provider_names, unit="指数点", daily=raw,
                                close=raw[-1]["close"], **_summary(raw, day)))
        elif qlib:
            results.append(dict(symbol=symbol, name=name, source=local["source"], unit="归一化收盘价，仅比较区间涨跌", daily=qlib,
                                **_summary(qlib, day)))
        else:
            gaps.append(f"{name} 在研究窗口内缺行情")
    return dict(source="qutumn 宽基指数序列", indexes=results, gaps=gaps, requested_date=day,
                **({} if results else {"gap": "研究窗口内没有宽基指数行情"}))


def breadth_context(bundle):
    info = bundle.get("market_context", {}).get("breadth")
    day = bundle["as_of"][:10]
    if not info or not bundle["start"] <= info["date"] <= day:
        return dict(gap="研究窗口内缺沪深300均线广度", basis=BREADTH_BASIS, requested_date=day)
    return dict(info, basis=BREADTH_BASIS, requested_date=day, latest_date=info["date"],
                status="截至查询日" if info["date"] == day else "仅有较早数据",
                limitation="不代表全A上涨、下跌或涨停家数")


def public_sector_rows(name, start, day):
    import akshare as ak
    frame = ak.stock_board_industry_index_ths(symbol=name, start_date=start.replace("-", ""), end_date=day.replace("-", ""))
    values = {}
    for d, op, high, low, close in frame[["日期", "开盘价", "最高价", "最低价", "收盘价"]].itertuples(index=False, name=None):
        d = date.fromisoformat(str(d)[:10]).isoformat()
        op, high, low, close = map(float, (op, high, low, close))
        if start <= d <= day and all(map(math.isfinite, (op, high, low, close))) and 0 < low <= min(op, close) <= max(op, close) <= high:
            values[d] = dict(date=d, open=op, high=high, low=low, close=close)
    return [values[d] for d in sorted(values)]


def sector_context(bundle, name, count, cache=None):
    day, start = bundle["as_of"][:10], bundle["start"]
    name = name.strip()
    if not name or len(name) > 48:
        raise ValueError("请提供同花顺行业板块全名")
    cache = Path(cache) if cache else None
    series = {}
    gaps = []
    try:
        if cache and cache.is_file():
            with closing(sqlite3.connect(cache.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sector_daily'").fetchone():
                    for d, op, high, low, close, observed in db.execute(
                        "SELECT day,open,high,low,close,observed FROM sector_daily WHERE name=? AND day BETWEEN ? AND ?", (name, start, day)):
                        series[d] = dict(date=d, open=op, high=high, low=low, close=close, obtained_at=observed)
    except (OSError, sqlite3.Error) as exc:
        gaps.append(f"行业缓存读取失败：{type(exc).__name__}")
    source = "qutumn 本地同花顺行业日线缓存"
    if bundle.get("online_enabled") and (day not in series or len(series) < count):
        try:
            fetched = public_sector_rows(name, start, day)
        except (KeyError, ValueError, OSError, TypeError, IndexError, ImportError, RuntimeError) as exc:
            fetched = []
            gaps.append(f"同花顺行业日线未取得：{type(exc).__name__}")
        if fetched:
            source = "同花顺行业指数 / AKShare"
            observed = datetime.now(timezone.utc).isoformat()
            for r in fetched:
                series[r["date"]] = dict(**r, obtained_at=observed)
            if cache:
                try:
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    with closing(sqlite3.connect(cache, timeout=10)) as db, db:
                        db.execute("CREATE TABLE IF NOT EXISTS sector_daily (name TEXT, day TEXT, open REAL, high REAL, low REAL, close REAL, observed TEXT, PRIMARY KEY(name,day))")
                        db.executemany("INSERT OR REPLACE INTO sector_daily VALUES(?,?,?,?,?,?,?)",
                                       [(name, r["date"], r["open"], r["high"], r["low"], r["close"], observed) for r in fetched])
                except (OSError, sqlite3.Error) as exc:
                    gaps.append(f"本次行情已取得，缓存写入失败：{type(exc).__name__}")
    data = [series[d] for d in sorted(series)][-count:]
    base = dict(source=source, sector=name, classification="同花顺行业指数", requested_date=day, gaps=gaps)
    if not data:
        return dict(**base, gap="缺少该名称在研究窗口内的行业日线；请核对同花顺行业全名")
    return {**base, **_summary(data, day), "daily": data}
