"""Exercise the public tool catalog on known windows without an LLM or trading jobs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json

from quantumn.config import load_config
from quantumn.runtime import ROOT
from quantumn.tools.market import TOOLS, query


def sample(key):
    symbol = TOOLS[key].example
    if key in ("income", "balance", "cashflow", "business", "holdings", "flows", "counterparties",
               "cn_ppi", "cn_cpi", "cn_pmi", "macro", "industry"):
        return symbol, "2025-12-01", "2026-11-30"
    if key in ("disclosures", "news", "fund_announcements", "daily"):
        return "SH588170" if key=="fund_announcements" else "SH688012", "2026-08-01", "2026-08-31"
    if key == "weights":
        return symbol, "2026-11-01", "2026-11-30"
    if key == "shares":
        return symbol, "2026-11-25", "2026-11-25"
    if key in ("members","local"):
        return symbol, "2025-06-03", "2025-06-06"
    return symbol, "2026-11-23", "2026-11-27"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true", help="重新请求在线渠道")
    args = parser.parse_args()
    root = load_config(ROOT/"configs/research.toml").data_dir

    def check(key):
        symbol, start, end = sample(key)
        summary = dict(tool=key, symbol=symbol, window=[start,end])
        try:
            packet = query(root,key,symbol,start,end,refresh=args.refresh)
            json.dumps(packet,allow_nan=False)
            if packet["count"] != len(packet["rows"]) or any(
                    r["date"] > end or (key != "industry" and r["date"] < start) for r in packet["rows"]):
                raise ValueError("记录数或日期越界")
            return dict(summary, **{k:packet[k] for k in ("status","count","warnings","data_quality","obtained_at","attempts")})
        except Exception as exc:
            return dict(summary,status="error",count=0,error=type(exc).__name__)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(check,TOOLS))
    print(json.dumps(results,ensure_ascii=False,indent=2))
    return int(any(not r["count"] for r in results))


if __name__ == "__main__":
    raise SystemExit(main())
