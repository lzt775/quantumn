"""Extract the pilot's reported values and their evidence from the archived PDFs."""

from argparse import ArgumentParser
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re

from pypdf import PdfReader


FIELDS = {
    "合并资产负债表": ("assets", re.compile(r"^(?:资产总计|资产合计|资产总额)")),
    "合并利润表": ("net_profit", re.compile(r"^(?:[一二三四五六七八九十]+、)?净利润(?:[（(]|$)")),
    "合并现金流量表": ("operating_cash_flow", re.compile(r"^经营活动产生的现金流量净额$")),
}
HEADING = re.compile(
    r"^(?:[一二三四五六七八九十0-9]+[、.．])?"
    r"(合并|母公司|公司)(?:年初到报告期末)?(资产负债表|利润表|现金流量表|所有者权益变动表)"
    r"(?:[（(](?:续|\d{4}年(?:\d{1,2}月\d{1,2}日|1[-－—–]\d{1,2}月))[）)]|[-－—]续)?$"
)
UNIT = re.compile(r"(?:单位[:：](?:人民币)?|以人民币|^人民币)(百万元|万元|千元|元)")
SCALES = {"元": 1, "千元": 1_000, "万元": 10_000, "百万元": 1_000_000}
DIGITS = r"(?:\d{1,3}(?:,\d{3})+|\d+)"
NUMBER = rf"(?:\({DIGITS}(?:\.\d{{2}})?\)|[-−－]?{DIGITS}(?:\.\d{{2}})?)"
PAIR = re.compile(rf"(?<![\d,.\-−－(])({NUMBER})\s+({NUMBER})$")
SINGLE_AMOUNT = re.compile(rf"(?<![\d,.\-−－(])({NUMBER})$")
DECIMAL = rf"[-−－]?{DIGITS}\.\d{{2}}"
JOINED_DECIMALS = re.compile(rf"(?<![\d,.\-−－(])({DECIMAL})({DECIMAL})$")
CFO_LABEL = "经营活动产生的现金流量净额"
REPORT_KIND = {
    "03-31": r"年(?:第)?[一1]季度",
    "06-30": r"年(?:半年度|中期)",
    "09-30": r"年(?:第)?[三3]季度",
    "12-31": r"(?:年)?年度",
}


@dataclass(frozen=True)
class SourceValue:
    current_cny: str
    comparative_cny: str
    reported_unit: str
    pdf_page: int
    heading_page: int
    source_row: str
    column_headers: list[str]


def compact(text):
    return re.sub(r"\s+", "", text)


def amount_in_cny(text, unit):
    numeric = text.replace(",", "").replace("−", "-").replace("－", "-")
    if numeric.startswith("("):
        numeric = "-" + numeric[1:-1]
    return format(Decimal(numeric) * SCALES[unit], "f")


def parse_report(path, filing):
    pdf = PdfReader(path)
    period = filing["period_end"]
    identity_pages = 12 if period.endswith("06-30") else 2
    cover = compact(" ".join(page.extract_text() for page in pdf.pages[:identity_pages]))
    kind = REPORT_KIND[period[5:]]
    chinese_year = period[:4].translate(str.maketrans("0123456789", "〇一二三四五六七八九"))
    if filing["symbol"][2:] not in cover or not re.search(rf"(?:{period[:4]}|{chinese_year}){kind}报告", cover):
        raise ValueError(f"cover does not identify {filing['symbol']} and {period}")

    facts = {}
    heading = None
    heading_page = 0
    headers = []
    unit = None
    pending = None
    suspects = []
    for page_number, page in enumerate(pdf.pages, start=1):
        plain = compact(page.extract_text())
        if heading not in FIELDS and not any(word[2:] in plain for word in FIELDS):
            continue
        layout = page.extract_text(extraction_mode="layout", layout_mode_space_vertically=False)
        for line in layout.splitlines():
            line = line.rstrip()
            key = compact(line)
            match = HEADING.fullmatch(key)
            if match:
                detected_heading = match[1] + match[2]
                if heading != detected_heading:
                    heading = detected_heading
                    heading_page = page_number
                    headers, unit, pending = [], None, None
                continue
            if key in {"财务报表附注", "财务报表附注-续", "财务报表附注（续）"}:
                break
            if heading not in FIELDS:
                continue
            field, label = FIELDS[heading]
            if field in facts:
                continue
            unit_match = UNIT.search(key) or re.search(r"人民币(百万元|万元|千元|元)$", key)
            if unit_match:
                unit = unit_match.group(1)
            if any(token in key for token in ("月30日", "月31日", "本期金额", "期末余额", "上期金额", "期初余额", "前三季度", "项目附注")):
                if line.strip() not in headers and len(headers) < 8:
                    headers.append(line.strip())
            label_text = compact(re.split(r"\s{2,}", line.lstrip(), maxsplit=1)[0])
            source_row = line.strip()
            match = PAIR.search(line) or JOINED_DECIMALS.search(line)
            amounts = match.groups() if match else None
            if pending is not None:
                prefix, prior_line, prior_page = pending
                pending = None
                if prior_page == page_number and field == "operating_cash_flow" and prefix + label_text == CFO_LABEL:
                    label_text = CFO_LABEL
                    source_row = prior_line.strip() + " / " + source_row
                    previous_pair = PAIR.search(prior_line) or JOINED_DECIMALS.search(prior_line)
                    if previous_pair:
                        amounts = previous_pair.groups()
                if prior_page == page_number and field == "net_profit" and re.fullmatch(r"列[）)]", label_text):
                    cells = [SINGLE_AMOUNT.search(fragment) for fragment in (prior_line, line)]
                    if all(cells) and cells[0].end() != cells[1].end():
                        label_text = prefix
                        amounts = tuple(cell[1] for cell in sorted(cells, key=lambda cell: cell.end()))
                        source_row = prior_line.strip() + " / " + source_row
            if not label.match(label_text):
                if field == "operating_cash_flow" and len(label_text) >= 7 and CFO_LABEL.startswith(label_text):
                    pending = (label_text, line, page_number)
                continue
            if amounts is None or unit is None:
                if field == "net_profit" and amounts is None and label_text.endswith("填"):
                    pending = (label_text, line, page_number)
                suspects.append((page_number, heading, unit, headers, source_row))
                continue
            facts[field] = SourceValue(
                current_cny=amount_in_cny(amounts[0], unit),
                comparative_cny=amount_in_cny(amounts[1], unit),
                reported_unit=unit,
                pdf_page=page_number,
                heading_page=heading_page,
                source_row=source_row,
                column_headers=headers.copy(),
            )
        if len(facts) == len(FIELDS):
            return {field: asdict(value) for field, value in facts.items()}
    raise ValueError(f"found {list(facts)} in {path.name}, ambiguous rows: {suspects[:6]}")


def extract_one(job):
    source_dir, filing = job
    path = source_dir / filing["pdf_name"]
    if sha256(path.read_bytes()).hexdigest() != filing["pdf_sha256"]:
        raise ValueError(f"PDF differs from filing manifest: {path.name}")
    try:
        facts = parse_report(path, filing)
    except ValueError as error:
        return None, {"pdf": path.name, "error": str(error)}
    return {**filing, "facts": facts}, None


def run(output):
    manifest = json.loads((output / "filing_manifest.json").read_text(encoding="utf-8"))
    jobs = [(output / "source_pdfs", filing) for filing in manifest["filings"]]
    rows, exceptions = [], []
    with ProcessPoolExecutor(max_workers=4) as pool:
        for row, error in pool.map(extract_one, jobs):
            if row is not None:
                rows.append(row)
                print(f"{row['symbol']} {row['period_end']}: three fields", flush=True)
            else:
                exceptions.append(error)
                print(error["error"], flush=True)
    result = {"statements": rows, "exceptions": exceptions}
    path = output / "statement_extraction.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(rows)}/{len(jobs)} complete reports in {path}", flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    run(parser.parse_args().output)
