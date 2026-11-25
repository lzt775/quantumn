"""Capture exchange day bars for the November ETF experiments in a separate, immutable snapshot."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
import requests

from quantumn.strategies.etf_forward_v1 import CODES

ROOT = Path(__file__).resolve().parents[1]
END = "2026-11-20"
SNAPSHOT = ROOT / "outputs" / "etf_rebuilt" / END
FIELDS = ["open", "high", "low", "close", "amount_cny"]
# Exchange-unit effective dates, independently documented in docs/三只ETF分配信号.md.
SPLITS = {"515050": "2026-05-13", "588170": "2026-07-06"}


def multiplier(dates, code):
    values = np.where(dates >= SPLITS[code], 3, 1) if code in SPLITS else np.ones(len(dates), dtype=int)
    return pd.Series(values, index=dates, name=code)


def capture():
    if SNAPSHOT.exists():
        read_snapshot()
        return
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=SNAPSHOT.parent) as temporary:
        stage = Path(temporary) / "snapshot"
        stage.mkdir()
        manifest = {}
        for code in CODES:
            resp = requests.get(f"https://yunhq.sse.com.cn:32042/v1/sh1/dayk/{code}",
                                params={"select": "date,open,high,low,close,volume,amount", "begin": -5000, "end": -1},
                                headers={"Referer": "https://www.sse.com.cn/"}, timeout=30)
            resp.raise_for_status()
            payload = resp.json()
            if payload["code"] != code:
                raise ValueError(f"Wrong symbol for {code}")
            q = pd.DataFrame(payload["kline"], columns=["date", "open", "high", "low", "close", "volume", "amount_cny"])
            q["date"] = pd.to_datetime(q.date.astype(str), format="%Y%m%d").dt.strftime("%Y-%m-%d")
            q = q.set_index("date").sort_index().loc[:END, FIELDS].apply(pd.to_numeric)
            first = {"588170": "2025-04-08", "588060": "2021-07-29", "515050": "2019-10-16"}[code]
            if (q.empty or q.index[0] != first or q.index[-1] != END or not q.index.is_unique
                    or not np.isfinite(q).all().all() or not q.gt(0).all().all()
                    or (q.low > q[["open", "close"]].min(axis=1)).any()
                    or (q.high < q[["open", "close"]].max(axis=1)).any()):
                raise ValueError(f"Incomplete or invalid exchange bars for {code}")
            previous = ROOT / "outputs/etf_daily_recovery/20261119T130333Z" / f"{code}_exchange.csv"
            if previous.is_file():
                old = pd.read_csv(previous, index_col="date")[FIELDS]
                np.testing.assert_allclose(q.loc[old.index], old, rtol=0, atol=1e-6)
            (stage / f"{code}.json").write_bytes(resp.content)
            csv = q.to_csv().encode()
            (stage / f"{code}.csv").write_bytes(csv)
            manifest[code] = dict(source=resp.url, fetched_at=datetime.now(timezone.utc).isoformat(),
                                  start=first, end=END, rows=len(q), raw_sha256=hashlib.sha256(resp.content).hexdigest(),
                                  csv_sha256=hashlib.sha256(csv).hexdigest())
        (stage / "sources.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        stage.rename(SNAPSHOT)


def read_share_volume(code, dates):
    """Recover exchange share counts omitted from the derived OHLC/amount CSV."""
    sources = json.loads((SNAPSHOT / "sources.json").read_bytes())
    raw = (SNAPSHOT / f"{code}.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != sources[code]["raw_sha256"]:
        raise ValueError(f"Exchange raw snapshot changed for {code}")
    payload = json.loads(raw)
    if payload["code"] != code:
        raise ValueError(f"Wrong volume symbol for {code}")
    bars = pd.DataFrame(payload["kline"], columns=["date", "open", "high", "low", "close", "shares", "amount"])
    index = pd.to_datetime(bars.date.astype(str), format="%Y%m%d").dt.strftime("%Y-%m-%d")
    shares = pd.to_numeric(bars.set_index(index, verify_integrity=True)["shares"]).reindex(dates)
    if not np.isfinite(shares).all() or (shares < 0).any():
        raise ValueError(f"Missing or invalid exchange share volume for {code}")
    return shares


def read_snapshot():
    if not (SNAPSHOT / "sources.json").is_file():
        raise FileNotFoundError("请先运行 scripts/rebuild_etf_inputs.py 获取交易所日线")
    sources = json.loads((SNAPSHOT / "sources.json").read_bytes())
    frames = {}
    for code in CODES:
        path = SNAPSHOT / f"{code}.csv"
        if hashlib.sha256(path.read_bytes()).hexdigest() != sources[code]["csv_sha256"]:
            raise ValueError(f"Exchange snapshot changed for {code}")
        frames[code] = pd.read_csv(path, index_col="date")
    return frames


if __name__ == "__main__":
    capture()
    print(SNAPSHOT)
