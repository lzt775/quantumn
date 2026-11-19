"""Extract operating profit from the same consolidated statement as audited net profit."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re

from pypdf import PdfReader
from extract_financial_pilot import PAIR, JOINED_DECIMALS, amount_in_cny, compact


PROJECT = Path(__file__).resolve().parents[1]
ARCHIVE = PROJECT / "outputs/01a0d206-1797-72e3-a158-b2dea8197a7e"
FUND = ARCHIVE / "etf_three_way_20261117"
OUT = PROJECT / "outputs/etf_earnings_breadth"
# Page-level readings for a scanned four-column table and two wrapped pairs.
VERIFIED_ROWS = {
    "3608da2f2e0222b4668ac36dd5dd1e2972bb99015cf9a9519c7b6b3f958ffa08":
        (9, "1,543,974", "2,912,938", "营业利润，2026 与 2025 年 1–3 月合并数，千元"),
    "aa54ebf3c8e86f64eb7782d7d049819b769a4d2f7daf4e0496cc7afe4c97c73e":
        (9, "577,083,556.40", "394,746,514.88", "营业利润，左列本期、右列上期，跨行"),
    "6f508be2da82fb7b1728e2e638b5ce721baa3cf98a64234db636358019d913f5":
        (61, "1,380,532,835.09", "1,031,612,095.83", "营业利润，左列本期、右列上期，跨行"),
}


def read_json(path):
    return json.loads(path.read_text("utf-8-sig"))


def extract(report, source):
    income = report["facts"]["net_profit"]
    file_hash = sha256(source.read_bytes()).hexdigest()
    if file_hash.lower() != report["sha256"].lower():
        raise ValueError(f"Report digest mismatch: {source}")
    result = {key: report[key] for key in ("code", "published_date", "period_end", "report_url")}
    result.update(file=str(source.relative_to(PROJECT)), sha256=file_hash,
                  unit=income["reported_unit"], headers=income["column_headers"])
    if file_hash in VERIFIED_ROWS:
        page, current, prior, evidence = VERIFIED_ROWS[file_hash]
        return dict(**result, page=page, row=evidence, current=str(amount_in_cny(current, result["unit"])),
                    prior=str(amount_in_cny(prior, result["unit"])))
    pdf = PdfReader(source)
    for page in range(income["heading_page"], income["pdf_page"] + 1):
        lines = pdf.pages[page-1].extract_text(extraction_mode="layout", layout_mode_space_vertically=False).splitlines()
        for line in lines:
            line = line.strip()
            if not re.match(r"^(?:[一二三四五六七]+、)?营业利润", compact(line)):
                continue
            amounts = PAIR.search(line) or JOINED_DECIMALS.search(line)
            if amounts:
                result.update(page=page, row=line, current=str(amount_in_cny(amounts[1], result["unit"])),
                              prior=str(amount_in_cny(amounts[2], result["unit"])))
                return result
    return dict(**result, missing="operating profit pair not identified in consolidated statement")


def main():
    OUT.mkdir(exist_ok=True)
    prior = read_json(ARCHIVE / "etf_fundamentals_20261117/financial_extract.json")
    added = read_json(ARCHIVE / "515050_breakdown_20261117/financial_extract.json")["positions"]
    prior += [item["company"] for item in added if item["newly_reviewed"]]
    hashes = {r["pdf_source"]: r["pdf_sha256"] for r in prior}
    jobs = []
    for row in read_json(FUND / "company_facts.json")["reports"]:
        if not row["period_end"].startswith("2026"):
            continue
        if "file" in row:
            path = FUND / "company_sources" / row["file"]
        else:
            name = row["code"] + "-2026Q3.pdf"
            path = next(ARCHIVE.glob("*/source_pdfs/" + name))
            row["sha256"] = hashes[row["report_url"]]
        jobs.append((row, path))
    supplement = OUT / "supplement"
    for row in read_json(supplement / "facts.json"):
        jobs.append((row, supplement / row["file"]))
    with ThreadPoolExecutor(max_workers=4) as pool:
        result = list(pool.map(lambda job: extract(*job), jobs))
    (OUT/"reports.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    print(len(result), "report versions;", [(r["code"], r["period_end"]) for r in result if "missing" in r])


if __name__ == "__main__":
    main()
