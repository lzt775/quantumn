"""Archive Eastmoney's issuer filing index for the two 2025 holdings snapshots."""
from concurrent.futures import ThreadPoolExecutor
import json

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from study_etf_policy_events import FUNDS, PROJECT

OUT = PROJECT / "outputs/etf_order_events"
START, END = "2025-08-01", "2025-11-30"
QUERY = "https://np-anotice-stock.eastmoney.com/api/security/ann"


def collect(code):
    rows = {}
    with requests.Session() as client:
        retry = Retry(total=3, backoff_factor=0.5,
                      status_forcelist=(429, 500, 502, 503, 504))
        client.mount("https://", HTTPAdapter(max_retries=retry))
        page = 1
        while True:
            response = client.get(QUERY, timeout=20, params=dict(
                sr=-1, page_size=100, page_index=page, ann_type="A",
                stock_list=code, begin_time=START, end_time=END))
            response.raise_for_status()
            data = response.json()["data"]
            batch = data["list"] or []
            for item in batch:
                if code not in {s["stock_code"] for s in item["codes"]}:
                    raise ValueError(f"Unexpected issuer in {code} query")
                rows[item["art_code"]] = {key: item[key] for key in (
                    "title", "art_code", "display_time", "notice_date", "columns")}
            total = data["total_hits"]
            if page * 100 >= total:
                if len(rows) != total:
                    raise ValueError(f"Incomplete title archive for {code}: {len(rows)}/{total}")
                return list(rows.values())
            if not batch:
                raise ValueError(f"Empty page {page} for {code}")
            page += 1


if __name__ == "__main__":
    reports = json.loads((FUNDS / "fund_holdings.json").read_text("utf8"))
    codes = {h["stock"] for report in reports if report["period_end"] in ("2025-06-30", "2025-09-30")
             for h in report["holdings"]}
    with ThreadPoolExecutor(max_workers=4) as pool:
        archive = dict(zip(sorted(codes), pool.map(collect, sorted(codes))))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "titles.json").write_text(json.dumps(archive, ensure_ascii=False, indent=2), "utf8")
    print(len(archive), "issuers,", sum(map(len, archive.values())), "disclosure titles")
