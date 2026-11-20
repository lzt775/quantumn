"""Extract dated fund-level figures from the archived quarterly disclosures."""
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


LABELS = {
    "assets_cny": "期末基金资产净值",
    "opening_shares": "期初基金份额总额",
    "subscriptions": "基金总申购份额",
    "redemptions": "基金总赎回份额",
    "split_change": "基金拆分变动份额",
    "closing_shares": "期期末基金份额总额",
}


def disclosure_pages(record, source_dir):
    path = source_dir / record["file"]
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader
        pages = [p.extract_text(extraction_mode="layout", layout_mode_space_vertically=False)
                 for p in PdfReader(path).pages]
    elif path.suffix.lower() == ".txt":
        pages = [path.read_text(encoding="utf-8-sig")]
    else:
        raise ValueError(f"{path.name}：未知季报格式")

    period = date.fromisoformat(record["period_end"])
    header = re.sub(r"\s+", "", "".join(pages[:4]))
    if (f"基金主代码{record['etf']}" not in header or
            f"{period.year}年{period.month}月{period.day}日" not in header):
        raise ValueError(f"{path.name}：季报代码或报告期不符")
    return pages


def read_product(record, source_dir):
    path = source_dir / record["file"]
    pages = disclosure_pages(record, source_dir)
    amounts, sources = {}, {}
    for page_no, page in enumerate(pages, 1):
        lines = page.splitlines()
        for position, line in enumerate(lines):
            compact = "".join(line.split())
            for field, label in LABELS.items():
                if label not in compact:
                    continue
                tail = compact.split(label, 1)[1]
                number = r"(-?[\d,]+\.\d+|[-—－])(?:份|元)?$"
                match = re.search(number, tail)
                source_row = line
                if not match and field == "split_change" and position + 1 < len(lines):
                    continuation = lines[position + 1].strip()
                    match = re.fullmatch(r'(?:以[“"]-[”"]填列[）)]\s*)?' + number, continuation)
                    source_row += " " + continuation
                if not match:
                    continue
                value = match[1].replace(",", "")
                if value in ("-", "—", "－"):
                    if field == "assets_cny":
                        continue
                    value = "0"
                amount = Decimal(value)
                if (field != "split_change" and amount < 0) or (field in amounts and amounts[field] != amount):
                    raise ValueError(f"{path.name}：{label}数值异常或不唯一")
                amounts[field] = amount
                sources[field] = {"pdf_page": page_no if path.suffix.lower() == ".pdf" else None,
                                  "row": " ".join(source_row.split())}
    missing = LABELS.keys() - amounts.keys()
    if missing:
        raise ValueError(f"{path.name}：缺少 {', '.join(LABELS[k] for k in sorted(missing))}")
    if (amounts["opening_shares"] + amounts["subscriptions"] - amounts["redemptions"]
            + amounts["split_change"] != amounts["closing_shares"]):
        raise ValueError(f"{path.name}：份额变动未对平")
    amounts["net_subscriptions"] = amounts["subscriptions"] - amounts["redemptions"]
    amounts["total_share_change"] = amounts["closing_shares"] - amounts["opening_shares"]
    return {**record, **{k: str(v) for k, v in amounts.items()}, "sources": sources}


def build_products(archive):
    manifest = json.loads((archive / "fund_manifest.json").read_text(encoding="utf-8-sig"))
    if not manifest:
        raise ValueError("季报清单为空")
    products = [read_product(r, archive / "fund_sources") for r in manifest]
    products.sort(key=lambda r: (r["etf"], r["period_end"], r["published_date"]))
    target = archive / "fund_products.json"
    with NamedTemporaryFile(dir=archive, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        temp.write_text(json.dumps(products, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return target, len(products)
