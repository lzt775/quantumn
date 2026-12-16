"""Refresh the three ETF close series and replay missing paper sessions locally."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from filelock import FileLock
import numpy as np
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quantumn.data.etf_research import INDEX
from quantumn.data.etf_research_market import market_history, nav_history, tracking_history
from quantumn.data.etf_sessions import FIRST_EXTENSION, SHANGHAI, last_closed, market_cache
from track_588170_gap import SOURCE, minute_prices
from track_etf_forward import (CODES, FIELDS, FIRST, PROJECT, ROOT, build, digest, fetch_closed, history,
                               publish, verified_inputs)


def exchange_daily(code, days):
    response = requests.get(f"https://yunhq.sse.com.cn:32042/v1/sh1/dayk/{code}",
                            params={"select": "date,open,high,low,close,volume,amount", "begin": -5000, "end": -1},
                            headers={"Referer": "https://www.sse.com.cn/"}, timeout=(5, 30))
    response.raise_for_status()
    raw = response.json()
    if raw["code"] != code:
        raise ValueError(f"{code} 交易所返回标的错误")
    other = {r["date"]: r for r in market_history("sh" + code, days[0], days[-1], "tencent")}
    quotes = {}
    for stamp, op, high, low, close, shares, amount in raw["kline"]:
        day = datetime.strptime(str(stamp), "%Y%m%d").date().isoformat()
        if day < days[0] or day > days[-1]:
            continue
        values = np.array([op, high, low, close, amount, shares], dtype=float)
        if (day in quotes or not np.isfinite(values).all() or values.min() <= 0 or
                day not in other or any(other[day][f] != v for f, v in zip(FIELDS[:4], values[:4]))):
            raise ValueError(f"{code} {day} 上交所日线重复、异常或与腾讯未复核一致")
        quotes[day] = dict(zip([*FIELDS, "shares"], values.tolist()), source=response.url,
                           checked_with=other[day]["source"])
    if sorted(quotes) != days:
        raise ValueError(f"{code} 交易所日线与日历不一致，差异日期 {sorted(set(days) ^ quotes.keys())[:5]}")
    return quotes


def update_minutes(cache, warnings):
    days = [day for day in cache["sessions"] if day > "2026-11-25" and day not in cache["minutes"]]
    if not days:
        return
    response = requests.get(SOURCE, params=dict(symbol="sh588170", scale=5, ma="no", datalen=5000),
                            headers={"Referer": "https://finance.sina.com.cn/"}, timeout=(5, 25))
    response.raise_for_status()
    bars = response.json()
    for day in days:
        try:
            _, _, pair = minute_prices(bars, day, cache["sessions"][day]["588170"])
        except (KeyError, ValueError):
            warnings.append(f"{day} 缺少可信的竞价后五分钟线")
            continue
        cache["minutes"][day] = dict(bars=pair, source=response.url, obtained_at=datetime.now(SHANGHAI).isoformat())


def supplement_exchange_index(series, days):
    """The SSE publishes 000688 on its exchange feed before the daily CSI export."""
    response = requests.get("https://yunhq.sse.com.cn:32042/v1/sh1/dayk/000688",
                            params={"select": "date,open,high,low,close,volume,amount",
                                    "begin": -len(days)-2, "end": -1},
                            headers={"Referer": "https://www.sse.com.cn/"}, timeout=(5, 15))
    response.raise_for_status()
    data = response.json()
    if data["code"] != "000688":
        raise ValueError("指数代码不匹配")
    prices = {datetime.strptime(str(row[0]), "%Y%m%d").date().isoformat(): float(row[4])
              for row in data["kline"]}
    for previous, day in zip(days, days[1:]):
        if day in series or day not in prices or previous not in series or previous not in prices:
            continue
        if round(prices[previous], 2) != round(series[previous]["close"], 2):
            raise ValueError("科创50前收与中证归档不一致")
        close = prices[day]
        if not np.isfinite(close) or close <= 0:
            raise ValueError("科创50收盘点位异常")
        series[day] = dict(date=day, indexCode="000688", close=round(close, 2),
                           changePct=round(100 * (close / prices[previous] - 1), 2),
                           source_url=response.url, obtained_at=datetime.now(SHANGHAI).isoformat())


def refresh(cache, calendar, end):
    start = calendar.index(FIRST_EXTENSION)
    days = calendar[start:calendar.index(end) + 1]
    if not days or (cache["sessions"] and max(cache["sessions"]) > end):
        raise ValueError("同步截止日早于当前数据版本")
    warnings = []
    closing = fetch_closed(end)[0] if end == datetime.now(SHANGHAI).date().isoformat() else {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        daily = {c: pool.submit(exchange_daily, c, days) for c in CODES}
        optional = {}
        next_day = (date.fromisoformat(end) + timedelta(days=1)).isoformat()
        for c in CODES:
            optional[c, "tracking_index"] = pool.submit(tracking_history, INDEX[c], days[0], end)
            optional[c, "nav"] = pool.submit(nav_history, c, days[0], next_day, {})
        frames = history()
        quotes = {c: job.result() for c, job in daily.items()}
        prior = {c: float(frames[c].close.iloc[-2]) for c in CODES}
        for day in days:
            path = ROOT / "sessions" / (day + ".json")
            frozen = json.loads(path.read_bytes())["quotes"] if path.exists() else {}
            saved = cache["sessions"].get(day)
            for c in CODES:
                q = quotes[c][day]
                q["prior_close"] = prior[c]
                prior[c] = q["close"]
                if day == end and closing and any(q[k] != v for k, v in closing[c].items()):
                    raise ValueError(f"{c} {day} 收盘快照与交易所日线不一致，等待收盘数据更新")
                if day == days[0]:
                    frozen[c] = frames[c].loc[day]
                for reference in (frozen.get(c), saved[c] if saved else None):
                    if reference is None:
                        continue
                    fields = [*FIELDS, *(k for k in ("shares", "prior_close") if k in reference)]
                    if any(reference[k] != q[k] for k in fields):
                        raise ValueError(f"{c} {day} 日线与历史记录冲突，请核对复权及来源")
                q["obtained_at"] = datetime.now(SHANGHAI).isoformat()
            cache["sessions"].setdefault(day, {c: quotes[c][day] for c in CODES})
        for (c, name), job in optional.items():
            series = cache[name].setdefault(c, {})
            label = "跟踪指数" if name == "tracking_index" else "单位净值"
            try:
                rows = job.result()
            except (requests.RequestException, ValueError, TypeError, KeyError) as exc:
                warnings.append(f"{c} {label} 查询失败 {type(exc).__name__}")
                rows = []
            for row in rows:
                if row["date"] in cache["sessions"]:
                    series.setdefault(row["date"], dict(row, obtained_at=datetime.now(SHANGHAI).isoformat()))
            if name == "tracking_index" and INDEX[c] == "000688" and set(days) - series.keys():
                try:
                    supplement_exchange_index(series, days)
                except (requests.RequestException, ValueError, TypeError, KeyError, IndexError) as exc:
                    warnings.append(f"科创50 交易所补查失败 {type(exc).__name__}")
            # Same-day NAV has no reliable release timestamp.
            expected = days if name == "tracking_index" else days[:-1]
            missing = sorted(set(expected) - series.keys())
            if missing:
                warnings.append(f"{c} {label} 缺 {len(missing)} 日，最近缺 {missing[-1]}")
    try:
        update_minutes(cache, warnings)
    except (requests.RequestException, TypeError, ValueError) as exc:
        warnings.append(f"分时查询失败 {type(exc).__name__}")
    cache.update(checked_at=datetime.now(SHANGHAI).isoformat(), warnings=warnings)


def replay(cache, calendar, freeze, outputs):
    frames = history()
    previous = parent = None
    plans = outputs / "etf_rebuilt/plans"
    plans.mkdir(parents=True, exist_ok=True)
    pending = []
    for day, daily in sorted(cache["sessions"].items()):
        if day < FIRST:
            continue
        original = outputs / "etf_forward_v1/sessions" / (day + ".json")
        quotes = {c: dict({k: daily[c][k] for k in FIELDS}, prior_close=frames[c].close.iloc[-1]) for c in CODES}
        if original.exists():
            record = json.loads(original.read_bytes())
            if (record["date"] != day or record["previous_sha256"] != parent or
                    record["protocol_sha256"] != freeze["protocol_sha256"] or
                    record["accounts"] != build(day, calendar, frames, quotes, previous, freeze)):
                raise ValueError(f"{day} 冻结账户重放不一致")
            previous, parent = record, digest(original)
            continue
        accounts = build(day, calendar, frames, quotes, previous, freeze)
        plan = dict(date=day, provenance="reconstructed", codes=list(CODES), quotes=quotes,
                    accounts=accounts, protocol_sha256=freeze["protocol_sha256"], last_frozen_sha256=parent)
        path = plans / (day + ".json")
        if path.exists():
            saved = json.loads(path.read_bytes())
            if any(saved.get(k) != v for k, v in plan.items()):
                raise ValueError(f"{day} 已有重建记录不一致")
        else:
            pending.append((path, plan))
        # The simulator compares two simulated times. Only real generation times go on disk.
        previous = dict(accounts=accounts, recorded_at=day + "T15:00:00+08:00")
    for path, plan in pending:
        publish(path, dict(plan, generated_at=datetime.now(SHANGHAI).isoformat()))
    return len(pending)


def main():
    outputs = PROJECT / "outputs"
    path = outputs / "etf_market/closed.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + ".lock", timeout=90):
        freeze, calendar = verified_inputs()
        cache = market_cache(outputs)
        end = last_closed()
        if end not in calendar or end == calendar[-1]:
            raise ValueError("冻结模拟日历需覆盖收盘日和下一个交易日，请先更新日历")
        refresh(cache, calendar, end)
        payload = json.dumps(cache, ensure_ascii=False, allow_nan=False)
        added = replay(cache, calendar, freeze, outputs)
        with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf8") as tmp:
            tmp.write(payload)
        Path(tmp.name).replace(path)
        print(f"三只 ETF 已核对至 {end}，新增历史重建 {added} 日。")
        for warning in cache["warnings"]:
            print(warning)


if __name__ == "__main__":
    main()
