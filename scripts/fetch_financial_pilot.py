"""Archive the public reports pinned for the financial-statement pilot."""

from argparse import ArgumentParser
from bisect import bisect_right
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import tomllib
from urllib.request import urlopen


PDF_HOST = "https://static.cninfo.com.cn/"
CHINA = timezone(timedelta(hours=8))


def read_cached_disclosures(directory):
    records = defaultdict(list)
    for cache in sorted(directory.glob("SH*.json")):
        raw = json.loads(cache.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or "response" not in raw:
            continue
        for item in raw["response"].get("announcements") or []:
            key = (item["secCode"], item["adjunctUrl"])
            records[key].append((cache.name, item))
    return records


def archive_report(pdf_path, url):
    if pdf_path.exists():
        raw = pdf_path.read_bytes()
    else:
        with urlopen(url, timeout=30) as response:
            raw = response.read()
    if not raw.startswith(b"%PDF-"):
        raise ValueError(f"expected a PDF for {url}")
    if not pdf_path.exists():
        temp = pdf_path.with_suffix(".part")
        temp.write_bytes(raw)
        temp.replace(pdf_path)
    return sha256(raw).hexdigest()


def run(config_path, output):
    config = tomllib.loads(config_path.read_text(encoding="utf-8"))
    settings = config["pilot"]
    project = config_path.resolve().parent.parent
    calendar = (project / settings["calendar"]).read_text(encoding="utf-8").splitlines()
    if calendar != sorted(set(calendar)):
        raise ValueError("trading calendar must be ordered and unique")
    memberships = defaultdict(list)
    for line in (project / settings["membership"]).read_text(encoding="utf-8").splitlines():
        symbol, start, end = line.split()
        memberships[symbol].append((start, end))
    periods = settings["report_periods"]
    pdf_dir = output / "source_pdfs"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    cached = read_cached_disclosures(output / "source_queries")
    filings = []
    for industry, companies in config["industries"].items():
        for symbol, name in companies.items():
            for period, locator in zip(periods, config["cninfo"][symbol], strict=True):
                if not any(start <= period <= end for start, end in memberships[symbol]):
                    raise ValueError(f"{symbol} was outside the historical pool on {period}")
                match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})/(\d+)\.PDF", locator)
                if match is None:
                    raise ValueError(f"invalid CNINFO locator: {locator}")
                published, document_id = match.groups()
                if date.fromisoformat(published) <= date.fromisoformat(period):
                    raise ValueError(f"disclosure precedes the period end: {locator}")
                path = "finalpage/" + locator
                evidence = cached.get((symbol[2:], path), [])
                for cache, item in evidence:
                    day = datetime.fromtimestamp(item["announcementTime"] / 1000, CHINA).date()
                    if day.isoformat() != published:
                        raise ValueError(f"disclosure date disagrees with {cache}")
                index = bisect_right(calendar, published)
                if index == len(calendar):
                    raise ValueError(f"calendar has no session after {published}")
                url = PDF_HOST + path
                pdf = pdf_dir / f"{symbol}_{period}_{document_id}.pdf"
                digest = archive_report(pdf, url)
                filings.append(
                    {
                        "industry": industry,
                        "symbol": symbol,
                        "name": name,
                        "period_end": period,
                        "published_date": published,
                        "publication_precision": "date_only",
                        "first_eligible_score_date": calendar[index],
                        "version": "original",
                        "version_rank": 1,
                        "announcement_id": document_id,
                        "url": url,
                        "pdf_name": pdf.name,
                        "pdf_sha256": digest,
                        "date_evidence": "cninfo_metadata_and_pdf_path" if evidence else "cninfo_pdf_path",
                        "raw_queries": [cache for cache, _ in evidence],
                    }
                )
    result = {
        "calendar": settings["calendar"],
        "membership": settings["membership"],
        "version_scope": "Pinned original reports. Later corrections are not comprehensively catalogued.",
        "filings": filings,
    }
    manifest = output / "filing_manifest.json"
    manifest.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Archived {len(filings)} reports in {manifest}")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configs/financial_pilot.toml"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.config, args.output)
