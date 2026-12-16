"""Resolve only references from provider results. Keep original bytes and page text."""
from contextlib import closing
from datetime import datetime
import hashlib
import io
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import BeautifulSoup
import requests

from .etf_sessions import SHANGHAI

EVENTS = ("news", "disclosures", "fund_announcements")
HOSTS = {"static.cninfo.com.cn", "pdf.dfcfw.com", "finance.eastmoney.com", "stock.eastmoney.com",
         "cj.sina.cn", "cj.sina.com.cn", "finance.sina.com.cn", "finance.sina.cn",
         "news.sina.com.cn", "tech.sina.com.cn", "k.sina.com.cn"}


def database(root):
    path = Path(root).parent / "market_cache" / "documents.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS refs (id TEXT PRIMARY KEY, metadata TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS originals (id TEXT PRIMARY KEY, url TEXT, fetched TEXT, body BLOB, pages TEXT)")
    return db


def resolve_url(url, day):
    parsed = urlsplit(url)
    if parsed.hostname == "www.cninfo.com.cn":
        doc = parse_qs(parsed.query).get("announcementId", [""])[0]
        if doc.isdigit():
            return f"https://static.cninfo.com.cn/finalpage/{day}/{doc}.PDF"
    if parsed.hostname in ("fund.eastmoney.com", "data.eastmoney.com"):
        match = re.search(r"[,/](AN[0-9]+)\.html$", parsed.path)
        if match:
            return f"https://pdf.dfcfw.com/pdf/H2_{match[1]}_1.pdf"
    if parsed.netloc in HOSTS and parsed.scheme in ("http", "https"):
        return parsed._replace(scheme="https", fragment="").geturl()


def register(root, symbol, rows):
    values = []
    for row in rows:
        url = row.get("新闻链接") or row.get("公告链接") or row.get("url")
        if not url:
            continue
        links = [url] + [a["url"] for a in row.get("alternates", [])]
        targets = list(dict.fromkeys(filter(None, (resolve_url(u, row["date"]) for u in links))))
        if not targets:
            continue
        meta = dict(symbol=symbol, date=row["date"], title=row.get("新闻标题") or row.get("公告标题") or row.get("title"),
                    source=url, targets=targets)
        payload = json.dumps(meta, ensure_ascii=False)
        ref = hashlib.sha256(payload.encode()).hexdigest()[:32]
        row["document_id"] = ref
        values.append((ref, payload))
    if values:
        with closing(database(root)) as db, db:
            db.executemany("INSERT OR IGNORE INTO refs VALUES (?,?)", values)


def download(url):
    for _ in range(4):
        if urlsplit(url).netloc not in HOSTS or not url.startswith("https://"):
            raise ValueError("原文跳转至未接入的来源")
        with requests.get(url, headers={"User-Agent":"Mozilla/5.0"}, timeout=(5, 25),
                          allow_redirects=False, stream=True) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers["Location"])
                continue
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_content(65536):
                data.extend(chunk)
                if len(data) > 64*1024*1024:
                    raise ValueError("原件超过 64 MiB，请直接打开来源")
            return url, bytes(data)
    raise ValueError("原文跳转过多")


def extract(data, url):
    if data.startswith(b"%PDF"):
        from pypdf import PdfReader
        try:
            return [page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages]
        except Exception as exc:
            raise ValueError("PDF 无法解析，请查看来源原件") from exc
    if urlsplit(url).path.lower().endswith(".pdf"):
        raise ValueError("来源未返回 PDF")
    try:
        text = data.decode("utf8")
    except UnicodeDecodeError:
        text = data.decode("gb18030", errors="replace")
    soup = BeautifulSoup(text, "html.parser")
    article = soup.select_one("#artibody, #ContentBody, #articleContent, .article-body, article")
    if not article:
        raise ValueError("未识别正文区域，请查看来源原文")
    for extra in article.select("script, style, iframe, .advert, .appendQr_wrap"):
        extra.decompose()
    return [article.get_text("\n", strip=True)]


def read_document(root, document_id, page=1):
    """Retrieve one physical PDF page or one HTML article, retaining all pages locally."""
    with closing(database(root)) as db:
        ref = db.execute("SELECT metadata FROM refs WHERE id=?", (document_id,)).fetchone()
        if not ref:
            raise ValueError("请先查询新闻或公告，使用返回的原文编号")
        meta = json.loads(ref[0])
        saved = db.execute("SELECT url,fetched,body,pages FROM originals WHERE id=?", (document_id,)).fetchone()
        if not saved:
            errors = []
            for target in meta["targets"]:
                try:
                    url, data = download(target)
                    pages = extract(data, url)
                    if not any(p.strip() for p in pages):
                        raise ValueError("原件无文字层，请打开来源核对")
                except (OSError, ValueError) as exc:
                    errors.append(str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
                    continue
                stamp = datetime.now(SHANGHAI).isoformat(timespec="seconds")
                with db:
                    db.execute("INSERT OR IGNORE INTO originals VALUES (?,?,?,?,?)",
                               (document_id, url, stamp, data, json.dumps(pages, ensure_ascii=False)))
                break
            else:
                raise ValueError("原文未取得 · " + " / ".join(errors))
        else:
            url, stamp, data, raw = saved
            pages = json.loads(raw)
        if not 1 <= page <= len(pages):
            raise ValueError(f"原件共有 {len(pages)} 页")
        return dict(**meta, document_id=document_id, url=url, obtained_at=stamp,
                    sha256=hashlib.sha256(data).hexdigest(), page=page, pages=len(pages),
                    text=pages[page-1], next_page=page+1 if page<len(pages) else None)
