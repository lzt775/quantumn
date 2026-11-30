"""Recover the disclosed top ten holdings from the project's frozen quarterly fund reports."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from quantumn.data.etf_products import disclosure_pages
from quantumn.data.etf_research import ARCHIVE


def top_holdings(record, sources):
    pdf = sources / record["file"]
    if hashlib.sha256(pdf.read_bytes()).hexdigest() != record["sha256"]:
        raise ValueError(f"{pdf.name}：与清单指纹不符")
    rows = []
    in_table = False
    for number, page in enumerate(disclosure_pages(record, sources), 1):
        for line in page.splitlines():
            if "前十名股票投资明细" in "".join(line.split()):
                in_table = True
            if not in_table:
                continue
            row = re.fullmatch(r"\s*(\d{1,2})\s+(\d{6})\s+(.+?)\s+([\d,]+)\s+([\d,.]+)\s+([\d.]+)\s*", line)
            if row:
                rank, stock, name, _, _, weight = row.groups()
                if int(rank) != len(rows)+1 or not 0 <= float(weight) <= 100 or any(h["stock"] == stock for h in rows):
                    raise ValueError(f"{pdf.name} 第 {number} 页持仓表异常")
                rows.append(dict(stock=stock, name=name.strip(), weight_pct=float(weight), pdf_page=number))
                if len(rows) == 10:
                    return {**record, "holdings": rows}
    raise ValueError(f"{pdf.name}：未完整识别前十名持仓")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=ROOT / "outputs" / ARCHIVE / "etf_three_way_20261117")
    folder = parser.parse_args().archive
    manifest = json.loads((folder / "fund_manifest.json").read_bytes())
    if not manifest:
        raise ValueError("季报清单为空")
    reports = [top_holdings(row, folder / "fund_sources") for row in manifest]
    with NamedTemporaryFile(dir=folder, mode="w", encoding="utf8", delete=False) as handle:
        json.dump(reports, handle, ensure_ascii=False, indent=2)
    Path(handle.name).replace(folder / "fund_holdings.json")
    print(f"已核对 {len(reports)} 份季报的披露持仓")
