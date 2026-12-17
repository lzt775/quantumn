"""Shared point-in-time inputs for account ETF experiments."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd
from quantumn.data.macro import archive


def event_features(dates, *, auction, events=None):
    """First local decision strictly after publication, never before the archived session."""
    cutoff = "09:25" if auction else "15:00"
    clock = pd.to_datetime([f"{d} {cutoff}" for d in dates]).tz_localize("Asia/Shanghai")
    categories = {"美国通胀":"uscpievent", "美国利率":"usrateevent"}
    result = pd.DataFrame(0., index=dates, columns=list(categories.values()))
    for item in archive() if events is None else events:
        field = categories.get(item["category"])
        if not field or not item.get("published") or not item.get("session"):
            continue
        published = pd.Timestamp(item["published"])
        if published.tzinfo is None or item["session"] < dates[0]:
            continue
        i = max(dates.searchsorted(item["session"]), clock.searchsorted(published, side="right"))
        if i < len(dates):
            result.at[dates[i], field] += 1
    return result


def peer_features(adjusted, ticker, *, auction):
    """Keep the actual calendar; never backfill missing peer prices."""
    prices = adjusted.drop(columns=[ticker])
    if auction:
        prices = prices.shift(1)
    result = {}
    for code, series in prices.items():
        result["peer" + code] = series
    return pd.DataFrame(result, index=adjusted.index)


def describe(frame):
    peers = [key for key in frame.columns if key.startswith("peer")]
    return dict({key: "Split-adjusted close of SH" + key[4:] +
            " at the last completed session (already aligned; use percentage changes for relative strength)."
            for key in peers},
            uscpievent="Archived US CPI announcements first observable at this decision. Zero means no archive match, not proof of no event.",
            usrateevent="Archived Fed decisions first observable at this decision. Partial archive; count, not direction. Retrospective publication alignment only.")


def research_inputs(frame, ticker, train, *, auction, root=None):
    """Only expose series observed in training. Never infer an all-clear from missing news."""
    root = root or Path(__file__).resolve().parents[1] / "outputs"
    dates = frame.index
    audit, extra = {}, describe(frame)
    history = root / "etf_research"

    def include(key, source, description, values):
        values = values.reindex(dates).astype("float32")
        sample = values.loc[train[0]:train[1]]
        known = sample.dropna()
        reason = ("训练期没有记录" if known.empty else
                  "训练期没有变化" if known.nunique() < 2 else "")
        audit[key] = dict(source=source, total=len(sample), count=len(known), reason=reason,
                          first=known.index[0] if len(known) else None, last=known.index[-1] if len(known) else None)
        if not reason:
            frame[key] = values
            extra[key] = description + " Missing means unavailable, never backfill."

    sectors = history / "market_sources.sqlite3"
    if sectors.exists():
        with closing(sqlite3.connect(sectors.resolve().as_uri()+"?mode=ro", uri=True)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sector_daily'").fetchone():
                for sector, key in (("半导体","semiclose"), ("通信设备","telecomclose")):
                    prices = pd.Series(dict(db.execute("SELECT day,close FROM sector_daily WHERE name=?",
                                                       (sector,))), dtype=float).reindex(dates)
                    include(key, sector+"行业指数 · sector_daily", sector+"行业收盘价，回溯行情，竞价已滞后一日。",
                            prices.shift(1) if auction else prices)
    earnings = root / "etf_earnings_breadth/daily_signal.csv"
    values = pd.Series(dtype=float)
    if earnings.exists():
        table = pd.read_csv(earnings, dtype={"etf":str})
        selected = table.loc[(table.etf == ticker) & table.eligible.eq(True)]
        values = selected.set_index("date").breadth
    include("profitbreadth", "已披露持仓 · daily_signal.csv",
            "已披露持仓中单季营业利润同比改善的权重占比，按披露日重建，延后一交易日。", values.reindex(dates).shift(1))
    reports = history / "reports.sqlite3"
    counts = pd.Series(index=dates, dtype=float)
    if reports.exists():
        clock = pd.to_datetime(dates).tz_localize("Asia/Shanghai")+pd.Timedelta("09:25:00" if auction else "15:00:00")
        earliest = {}
        with closing(sqlite3.connect(reports.resolve().as_uri()+"?mode=ro", uri=True)) as db:
            records = db.execute("SELECT created_at,evidence FROM etf_research WHERE ticker=?", (ticker,))
            for created, payload in records:
                for item in json.loads(payload).get("news", []):
                    key = item.get("url") or item.get("title")
                    stamps = [pd.Timestamp(t) for t in (item.get("published"),item.get("obtained_at") or created) if t]
                    if not key or len(stamps)!=2 or any(t.tzinfo is None for t in stamps):
                        continue
                    available = max(stamps)
                    earliest[key] = min(earliest.get(key,available),available)
        for stamp in earliest.values():
            i = clock.searchsorted(stamp, side="right")
            if 0 < i < len(clock):
                counts.iloc[i] = (0 if pd.isna(counts.iloc[i]) else counts.iloc[i]) + 1
    include("newscount","ETF 新闻 · reports.sqlite3","同时满足已公开与已取得，按链接去重的新增新闻条数。",counts)
    return extra, audit
