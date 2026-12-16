"""Closed exchange sessions shared by the dashboard, research and replay."""
from datetime import datetime, timedelta, timezone
import json
import tomllib
from pathlib import Path


SHANGHAI = timezone(timedelta(hours=8))
PROJECT = Path(__file__).resolve().parents[3]
DATA_DIR = tomllib.loads((PROJECT / "configs/research.toml").read_text(encoding="utf8"))["paths"]["data_dir"]
CALENDAR = PROJECT / DATA_DIR / "calendars/day_future.txt"
FIRST_EXTENSION = "2026-11-18"


def last_closed(now=None):
    now = (now or datetime.now(SHANGHAI)).astimezone(SHANGHAI)
    limit = (now.date() - timedelta(days=now.hour < 15)).isoformat()
    days = CALENDAR.read_text().split()
    if not days or days[-1] < limit:
        raise ValueError("请先更新交易日历，当前日历未覆盖所查日期")
    return max(day for day in days if day <= limit)


def market_cache(outputs):
    path = outputs / "etf_market/closed.json"
    if not path.is_file():
        return {"sessions": {}, "tracking_index": {}, "nav": {}, "minutes": {}}
    return json.loads(path.read_bytes())
