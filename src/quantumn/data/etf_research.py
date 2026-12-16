"""Build dated ETF evidence from the same archives used for quantitative research."""
import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from quantumn.data.etf_attribution import attribution_events
from quantumn.data.etf_sessions import market_cache

INDEX = {"588170": "950125", "588060": "000688", "515050": "931079"}
SHANGHAI = timezone(timedelta(hours=8))
ARCHIVE = "01a0d206-1797-72e3-a158-b2dea8197a7e"


def rows(path):
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def load(path, default):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else default


def evidence(outputs: Path, ticker, start, cutoff):
    day = cutoff.date().isoformat()
    archive = outputs / ARCHIVE
    history = archive / "etf_core_cash_20261118/history"
    funds = archive / "etf_three_way_20261117"
    data = {"ticker": ticker, "start": start, "as_of": cutoff.isoformat(), "gaps": []}
    cache = market_cache(outputs)
    # A backfilled close can describe a historical session, never its opening auction.
    def visible(d):
        return start <= d <= day and (d < day or cutoff.hour >= 15)

    closed = {d: row for d, row in cache["sessions"].items() if visible(d)}

    def quotes(code):
        path = history / f"{code}_exchange.csv"
        by_day = {r["date"]: {k: r[k] for k in ("date", "close", "amount_cny", "return_pct")}
                  | {"source": path.name} for r in rows(path) if visible(r["date"])}
        intraday = archive / f"etf_core_cash_20261118/intraday/tencent_{code}_101.json"
        record = load(intraday, {}).get("data", {}).get("sh" + code, {})
        if record.get("day"):
            d, _, close, _, _, _ = record["day"][-1]
            quote = record["qt"]["sh" + code]
            if visible(d) and quote[30].startswith(d.replace("-", "")):
                by_day[d] = {"date": d, "close": float(close), "amount_cny": float(quote[35].split("/")[-1]),
                             "return_pct": float(quote[32]), "source": intraday.name}
        for path in sorted((outputs / "etf_forward_v1/sessions").glob("*.json")):
            if not start <= path.stem <= day:
                continue
            record = load(path, {})
            if datetime.fromisoformat(record["recorded_at"]) > cutoff:
                continue
            q = record["quotes"][code]
            by_day[path.stem] = {"date": path.stem, "close": q["close"], "amount_cny": q["amount_cny"],
                                 "return_pct": round(100 * (q["close"] / q["prior_close"] - 1), 4),
                                 "source": record["sources"][code]["tencent_url"]}
        for d, daily in closed.items():
            q = daily[code]
            by_day.setdefault(d, dict(date=d, close=q["close"], amount_cny=q["amount_cny"],
                                      return_pct=round(100 * (q["close"] / q["prior_close"] - 1), 4),
                                      source=q["source"], obtained_at=q["obtained_at"], reconstructed=True))
        return [by_day[d] for d in sorted(by_day)]

    data["prices"] = quotes(ticker)
    data["peer_returns_pct"] = {c: [[q["date"], q["return_pct"]] for q in quotes(c)] for c in INDEX if c != ticker}
    index_path = history / f"{INDEX[ticker]}_price_index.csv"
    data["tracking_index"] = [{k: r[k] for k in ("date", "indexCode", "close", "changePct", "source_url")}
                              for r in rows(index_path) if visible(r["date"]) and r["published_by_date"] == "True"]
    # NAV files lack a release timestamp. Only use prior valuation dates.
    nav_path = history / f"{ticker}_nav.csv"
    closes = {q["date"]: float(q["close"]) for q in data["prices"]}
    data["nav"] = [{"date": r["date"], "unit_nav": float(r["y"]), "source": nav_path.name,
                    "premium_pct": round(100 * (closes[r["date"]] / float(r["y"]) - 1), 3)}
                   for r in rows(nav_path) if r["date"] < day and r["date"] in closes and float(r["y"]) > 0]
    for section in ("tracking_index", "nav"):
        for d, row in sorted(cache[section].get(ticker, {}).items()):
            if d not in closed or (section == "nav" and d >= day):
                continue
            item = dict(row, reconstructed=True)
            if section == "nav":
                item["premium_pct"] = round(100 * (closes[d] / item["unit_nav"] - 1), 3)
            data[section].append(item)
    holding = max((f for f in load(funds / "fund_holdings.json", []) if f["etf"] == ticker
                   and f["published_date"] < day), key=lambda f: (f["period_end"], f["published_date"]), default=None)
    data["disclosed_holdings"] = holding
    data["fund_products"] = sorted(
        (r for r in load(funds / "fund_products.json", []) if r["etf"] == ticker and r["published_date"] < day),
        key=lambda r: (r["period_end"], r["published_date"]))
    disclosed = {(r["period_end"], r["published_date"]) for r in load(funds / "fund_manifest.json", [])
                 if r["etf"] == ticker and r["published_date"] < day}
    cached = {(r["period_end"], r["published_date"]) for r in data["fund_products"]}
    if disclosed - cached:
        periods = "、".join(sorted({p for p, _ in disclosed - cached}))
        data["gaps"].append(f"已归档季报尚未提取产品资料（{periods}），请运行 scripts/extract_etf_products.py")
    elif not cached:
        data["gaps"].append("截至分析日未取得此前已披露的基金季度产品资料")
    companies = {r["stock"] for r in holding["holdings"]} if holding else set()
    reports = load(funds / "company_facts.json", {}).get("reports", [])
    data["financials"] = []
    for company in sorted(companies):
        report = max((r for r in reports if r["code"] == company and r["published_date"] < day),
                     key=lambda r: (r["period_end"], r["published_date"]), default=None)
        if report:
            data["financials"].append({k: report[k] for k in ("code", "period_end", "published_date", "report_url")}
                | {"figures": {k: {key: v.get(key) for key in ("current_cny", "comparative_cny", "pdf_page", "source_row")}
                               for k, v in report["facts"].items() if isinstance(v, dict)}})
    data["news"] = [{"published": r["published"], "title": r["event"], "url": r["source"]}
                    for r in rows(outputs / "etf_policy_events/timeline.csv")
                    if start <= r["shanghai"][:10] and datetime.fromisoformat(r["published"]) <= cutoff]
    data["attribution_events"] = attribution_events(outputs, ticker, start, cutoff)
    return data
