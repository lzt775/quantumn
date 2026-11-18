"""Check availability and TTM comparability for the archived reporting sample."""

from argparse import ArgumentParser
from collections import defaultdict
import csv
from dataclasses import asdict
from datetime import date, timedelta
from decimal import Decimal
import json
from pathlib import Path

from quantumn.data.financial_statements import Statement, reconcile_quarter_ttm, statement_as_of


METRICS = ("operating_cash_flow", "net_profit", "assets")
DISCLOSURE_FIELDS = (
    "industry", "symbol", "name", "period_end", "published_date", "first_eligible_score_date",
    "publication_precision", "version", "version_rank", "date_evidence", "url", "pdf_name", "pdf_sha256",
)


def to_statement(item):
    facts = item["facts"]
    current = [Decimal(facts[field]["current_cny"]) for field in METRICS]
    comparable = [Decimal(facts[field]["comparative_cny"]) for field in METRICS]
    return Statement(
        item["symbol"], date.fromisoformat(item["period_end"]), date.fromisoformat(item["published_date"]),
        date.fromisoformat(item["first_eligible_score_date"]), item["version_rank"], *current, *comparable,
    )


def csv_row(item):
    row = {key: item[key] for key in DISCLOSURE_FIELDS}
    for field in METRICS:
        record = item["facts"][field]
        for label in ("current_cny", "comparative_cny", "reported_unit", "pdf_page"):
            row[f"{field}_{label}"] = record[label]
    return row


def write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def run(output):
    extraction = json.loads((output / "statement_extraction.json").read_text(encoding="utf-8"))
    if extraction["exceptions"]:
        raise ValueError("resolve incomplete extracts before computing TTM")
    rows = extraction["statements"]
    by_symbol = defaultdict(list)
    for row in rows:
        by_symbol[row["symbol"]].append(to_statement(row))

    checked = []
    for symbol, statements in by_symbol.items():
        periods = sorted({item.period_end for item in statements})
        prior_end, annual_end, current_end = periods
        original = min(
            (item for item in statements if item.period_end == current_end),
            key=lambda item: item.available_on,
        )
        day_before = original.available_on - timedelta(days=1)
        if statement_as_of(statements, symbol, current_end, day_before) is not None:
            raise ValueError(f"{symbol}: report visible before its eligibility date")
        score_date = original.available_on
        current = statement_as_of(statements, symbol, current_end, score_date)
        annual = statement_as_of(statements, symbol, annual_end, score_date)
        prior = statement_as_of(statements, symbol, prior_end, score_date)
        if current is None or annual is None or prior is None:
            raise ValueError(f"{symbol}: required earlier reports missing on {score_date}")
        result = reconcile_quarter_ttm(current, annual, prior)
        meta = next(row for row in rows if row["symbol"] == symbol)
        checked.append({
            "industry": meta["industry"],
            "symbol": symbol,
            "name": meta["name"],
            "period_end": current.period_end,
            "published_on": current.published_on,
            "available_on": result.available_on,
            "calendar_days_since_period_end": (current.published_on - current.period_end).days,
            "status": "comparable" if result.operating_cash_flow is not None else "basis_differs",
            "operating_cash_flow_ttm": result.operating_cash_flow,
            "net_profit_ttm": result.net_profit,
            "assets": result.assets,
            "cash_profit_gap_ratio": result.cash_profit_gap_ratio,
            "cash_flow_restated_by": result.cash_flow_restated_by,
            "net_profit_restated_by": result.net_profit_restated_by,
            "assets_restated_by": result.assets_restated_by,
        })
    write_csv(output / "statement_facts.csv", [csv_row(row) for row in rows])
    write_csv(output / "ttm_review.csv", checked)
    (output / "ttm_review.json").write_text(
        json.dumps(checked, default=str, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(f"{len(rows)} reports, {len(checked)} issuers")
    for row in checked:
        print(
            row["symbol"], row["available_on"], row["status"], row["operating_cash_flow_ttm"],
            row["net_profit_ttm"], row["cash_flow_restated_by"], row["net_profit_restated_by"],
            row["assets_restated_by"],
        )


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    run(parser.parse_args().output)
