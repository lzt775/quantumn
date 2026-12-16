"""Per-provider snapshots. Keep fetch time distinct from query time."""
from contextlib import closing
from datetime import datetime, timedelta
import json
from pathlib import Path
import sqlite3
import subprocess

from .etf_sessions import SHANGHAI

# These adapters return full series, independent of the requested date range.
FULL = {"macro", "counterparties", "cn_cpi", "cn_ppi", "cn_pmi", "business", "us_daily", "industry",
        "income", "balance", "cashflow", "flows"}
CACHEABLE = FULL | {"treasury", "holdings", "disclosures", "fund_announcements", "daily", "qfq", "hfq", "nav", "news","minutes"}


def cache_key(tool, symbol, start, end, source):
    if tool.startswith("cn_") or tool in ("treasury","macro"):
        symbol = "*"
    window = [] if tool in FULL else [start[:4]] if tool in ("treasury","holdings") else [start,end]
    return json.dumps([2 if tool in ("counterparties","news") else 1,source,tool,symbol,*window])


def retrieve(root, tool, symbol, start, end, source, load, attempt, refresh=False):
    if tool not in CACHEABLE:
        return load()
    store = Path(root).parent / "market_cache" / "sources.sqlite3"
    store.parent.mkdir(parents=True, exist_ok=True)
    key = str(Path(root).resolve())+"|"+cache_key(tool,symbol,start,end,source)
    now = datetime.now(SHANGHAI)
    ttl = timedelta(minutes=15) if tool in ("news","daily","qfq","hfq","us_daily","minutes") else timedelta(hours=6)
    with closing(sqlite3.connect(store,timeout=10)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS snapshots (key TEXT PRIMARY KEY, fetched TEXT, payload TEXT)")
        old = db.execute("SELECT fetched,payload FROM snapshots WHERE key=?",(key,)).fetchone()
        if old and not refresh and timedelta(0)<=now-datetime.fromisoformat(old[0])<ttl:
            attempt.update(cache="hit",obtained_at=old[0])
            return json.loads(old[1])
        try:
            rows = load()
        except (OSError,ValueError,KeyError,TypeError,IndexError,subprocess.TimeoutExpired) as exc:
            if not old or refresh:
                raise
            attempt.update(cache="stale",obtained_at=old[0],refresh_error=type(exc).__name__)
            return json.loads(old[1])
        stamp = datetime.now(SHANGHAI).isoformat(timespec="seconds")
        attempt.update(cache="live",obtained_at=stamp)
        if rows:
            data = json.dumps(rows,ensure_ascii=False,allow_nan=False)
            with db:
                db.execute("INSERT OR REPLACE INTO snapshots VALUES (?,?,?)",(key,stamp,data))
        return rows
