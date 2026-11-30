"""Backfill the two Shanghai five-minute bars used by the 588170 auction protocol."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile

import requests

from track_etf_forward import SHANGHAI

SOURCE = "https://api-ddc-wscn.awtmt.com/market/kline"
SYMBOL = "588170.SS"
TIMES = ("09:35:00", "09:40:00")


def historical_bars(days, cache_dir):
    start, end = days[0], days[-1]
    cache_dir = Path(cache_dir)
    path = cache_dir / f"wscn_588170_5m_unadjusted_{start}_{end}.json"
    if path.is_file():
        return json.loads(path.read_bytes())["bars"]

    first = datetime.fromisoformat(start).replace(tzinfo=SHANGHAI)
    cursor = datetime.fromisoformat(end + "T15:05").replace(tzinfo=SHANGHAI)
    records = {}
    with requests.Session() as client:
        client.headers.update({"Referer": "https://wallstreetcn.com/", "User-Agent": "Mozilla/5.0"})
        while cursor >= first:
            response = client.get(SOURCE, params=dict(prod_code=SYMBOL, period_type=300,
                tick_count=1500, adjust_price_type="none", timestamp=int(cursor.timestamp()),
                fields="tick_at,open_px,close_px,high_px,low_px,turnover_volume"), timeout=25)
            response.raise_for_status()
            data = response.json()["data"]
            lines = data["candle"].get(SYMBOL, {}).get("lines", [])
            if not lines:
                raise ValueError(f"{SYMBOL} 五分钟源未覆盖 {cursor.date()}")
            earliest = cursor
            for line in lines:
                bar = dict(zip(data["fields"], line, strict=True))
                stamp = datetime.fromtimestamp(bar["tick_at"], timezone.utc).astimezone(SHANGHAI)
                if stamp > cursor:
                    raise ValueError("五分钟源返回了请求截止后的行情")
                earliest = min(earliest, stamp)
                if stamp < first or stamp.strftime("%H:%M:%S") not in TIMES:
                    continue
                day = stamp.strftime("%Y-%m-%d %H:%M:%S")
                records[day] = dict(day=day, open=bar["open_px"], close=bar["close_px"],
                    high=bar["high_px"], low=bar["low_px"], volume=bar["turnover_volume"])
            if earliest == cursor and len(lines) > 1:
                raise ValueError("历史五分钟行情分页未向前推进")
            cursor = earliest - timedelta(seconds=1)
    bars = [records[k] for k in sorted(records)]
    missing = [day for day in days if any(f"{day} {time}" not in records for time in TIMES)]
    if missing:
        raise ValueError(f"历史五分钟行情缺少开盘两根线，共 {len(missing)} 个交易日，首日 {missing[0]}")
    cache_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=cache_dir, mode="w", encoding="utf-8", delete=False) as tmp:
        json.dump(dict(source=SOURCE, symbol=SYMBOL, period_seconds=300, adjustment="none", bars=bars), tmp)
    Path(tmp.name).replace(path)
    return bars
