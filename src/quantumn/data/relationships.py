"""Reported company relationships and dated CSI snapshots for retrospective research."""
from contextlib import closing
from calendar import monthrange
from datetime import date, datetime
import json
import math
from pathlib import Path
import re
import sqlite3

import requests

from .etf_sessions import SHANGHAI


def counterparties(symbol):
    url = f"https://basic.10jqka.com.cn/{symbol[2:]}/operate.html"
    response = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=(5, 15))
    response.raise_for_status()
    return parse_partners(response.content.decode("gb18030", errors="replace"), symbol, url)


def parse_partners(html, symbol, url):
    from bs4 import BeautifulSoup

    page = BeautifulSoup(html, "html.parser")
    panel = page.select_one("#provider")
    if not page.title or symbol[2:] not in page.title.text or panel is None:
        raise ValueError("未识别公司经营分析页面")
    dates = {int(a["tag"]): date.fromisoformat(a.get_text(strip=True)).isoformat()
             for a in panel.select(".operateTab")}
    sections = panel.select(".bd > .m_tab_content")
    if set(dates) != set(range(len(sections))) or len(set(dates.values())) != len(sections):
        raise ValueError("报告期与表格无法匹配")
    rows = []
    for i, section in enumerate(sections):
        seen = set()
        for table in section.select("table"):
            header = table.find("tr").get_text(strip=True)
            side = "客户" if "客户名称" in header else "供应商" if "供应商名称" in header else None
            if not side or side in seen or "占比" not in header:
                raise ValueError("无法识别交易对手表头")
            seen.add(side)
            total = 0
            for tr in table.select("tbody tr"):
                cells = [c.get_text(strip=True) for c in tr.select("td")]
                if len(cells) < 2:
                    continue
                name, amount, ratio = cells
                pct = float(ratio[:-1]) if ratio.endswith("%") else None
                if pct is not None:
                    total += pct
                    if not 0 <= pct <= 100 or total > 100.05:
                        raise ValueError("交易对手占比异常")
                identity = "待核对"
                if re.fullmatch(r"(?:客户|供应商|公司|单位|第)?[一二三四五A-Za-z0-9]+名?|[-—*]+|未披露", name):
                    identity = "匿名"
                elif re.search(r"有限(?:责任)?公司|集团|股份公司|银行|研究院", name):
                    identity = "列明名称"
                rows.append(dict(date=dates[i], relation=side, reported_name=name, identity=identity,
                                 amount_text=amount, ratio_pct=pct, source=url))
    return rows


def index_code(symbol):
    from .etf_research import INDEX

    if symbol.startswith("SH5") and symbol[2:] in INDEX:
        return INDEX[symbol[2:]]
    if symbol.startswith(("SH000", "CSI")):
        return symbol.removeprefix("SH").removeprefix("CSI")
    raise ValueError("请指定中证指数代码，如 CSI950125、SH000300，或使用已建立跟踪映射的 ETF")


def parse_weights(data, code, url):
    import xlrd

    try:
        sheet = xlrd.open_workbook(file_contents=data).sheet_by_index(0)
    except Exception as exc:
        raise ValueError("无法解析中证权重文件") from exc
    if sheet.ncols != 10 or sheet.nrows < 2 or "权重" not in sheet.cell_value(0, 9):
        raise ValueError("中证文件列不匹配")
    exchanges = {"上海证券交易所": "SH", "深圳证券交易所": "SZ", "北京证券交易所": "BJ"}
    rows = []
    for n in range(1, sheet.nrows):
        day, index, _, _, stock, name, _, exchange, _, weight = sheet.row_values(n)
        if int(index) != int(code) or exchange not in exchanges:
            raise ValueError("指数代码或交易所不匹配")
        rows.append(dict(date=date.fromisoformat(str(int(day))).isoformat(), index_code=code,
                         symbol=f"{exchanges[exchange]}{int(stock):06d}", name=name,
                         weight_pct=float(weight), source=url))
    validate_weights(rows)
    return sorted(rows, key=lambda r: -r["weight_pct"])


def validate_weights(rows):
    if len({r["date"] for r in rows}) != 1 or len({r["symbol"] for r in rows}) != len(rows):
        raise ValueError("日期混杂或成分重复")
    weights = [r["weight_pct"] for r in rows]
    if any(not 0 <= w <= 100 for w in weights) or abs(math.fsum(weights)-100) > .0005*len(rows)+.005:
        raise ValueError("权重缺失或合计异常")


def months(start, end):
    current = date.fromisoformat(start).replace(day=1)
    while current.isoformat() <= end:
        last = current.replace(day=monthrange(current.year, current.month)[1])
        yield max(current.isoformat(), start), min(last.isoformat(), end)
        if last.isoformat() >= end:
            break
        current = date.fromordinal(last.toordinal()+1)


def tushare_month(code, left, right, token):
    ticker = code + (".SH" if code.startswith("000") else ".CSI")
    response = requests.post("https://api.tushare.pro", json=dict(
        api_name="index_weight", token=token, fields="index_code,con_code,trade_date,weight",
        params=dict(index_code=ticker, start_date=left.replace("-", ""), end_date=right.replace("-", ""))),
        timeout=(5, 20), allow_redirects=False)
    response.raise_for_status()
    payload = response.json()
    if payload["code"] != 0:
        raise ValueError("Tushare 未返回权重，请核对指数代码、接口权限与调用额度")
    data = payload["data"]
    rows = []
    for item in data["items"]:
        r = dict(zip(data["fields"], item, strict=True))
        day = date.fromisoformat(r["trade_date"]).isoformat()
        stock, market = r["con_code"].split(".")
        if (r["index_code"] != ticker or not left <= day <= right or not re.fullmatch("[0-9]{6}", stock)
                or market not in ("SH","SZ","BJ") or day > datetime.now(SHANGHAI).date().isoformat()):
            raise ValueError("权重返回范围异常")
        rows.append(dict(date=day, symbol=market+stock, index_code=code, weight_pct=float(r["weight"]),
                         provider="tushare", source="https://tushare.pro/document/2?doc_id=96"))
    if rows:
        validate_weights(rows)
    return sorted(rows, key=lambda r: -r["weight_pct"])


def weight_history(root, symbol, start, end, source, note, refresh):
    code = index_code(symbol)
    url = f"https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/closeweight/{code}closeweight.xls"
    store = Path(root).parent / "market_cache" / "weights.sqlite3"
    store.parent.mkdir(parents=True, exist_ok=True)
    attempts, warnings, rows, quality = [], [], [], []
    now = datetime.now(SHANGHAI)
    with closing(sqlite3.connect(store, timeout=10)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS weights (code TEXT, day TEXT, fetched TEXT, xls BLOB, PRIMARY KEY(code,day))")
        db.execute("CREATE TABLE IF NOT EXISTS checks (code TEXT PRIMARY KEY, checked TEXT)")
        last = db.execute("SELECT MAX(checked) FROM checks WHERE code=?", (code,)).fetchone()[0]
        if source == "csindex" or (source == "auto" and (refresh or not last or last[:10] != now.date().isoformat())):
            attempt = dict(source="csindex", window=[start, end])
            attempts.append(attempt)
            try:
                response = requests.get(url, timeout=(5, 15))
                response.raise_for_status()
                live = parse_weights(response.content, code, url)
                day = live[0]["date"]
                if day > now.date().isoformat():
                    raise ValueError("快照日期超前")
                with db:
                    db.execute("INSERT OR IGNORE INTO weights VALUES (?,?,?,?)",
                               (code, day, now.isoformat(timespec="seconds"), response.content))
                    db.execute("INSERT OR REPLACE INTO checks VALUES (?,?)", (code, now.date().isoformat()))
                attempt.update(status="success", returned_range=[day, day], count=len(live))
            except (OSError, ValueError, TypeError, IndexError) as exc:
                attempt.update(status="unavailable", error=type(exc).__name__)
                warnings.append("中证权重文件下载或校验失败，请核对指数与市场范围。")
        archive = dict(source="weight_archive", window=[start, end])
        if source != "tushare":
            attempts.append(archive)
        bounds = db.execute("SELECT MIN(day), MAX(day) FROM weights WHERE code=?", (code,)).fetchone()
        if bounds[0]:
            archive["returned_range"] = list(bounds)
        for day, fetched, data in db.execute(
                "SELECT day,fetched,xls FROM weights WHERE code=? AND day BETWEEN ? AND ? ORDER BY day",
                (code, start, end)):
            if source == "tushare":
                break
            try:
                batch = parse_weights(data, code, url)
                if day != batch[0]["date"]:
                    raise ValueError("归档日期不一致")
            except (ValueError, TypeError, IndexError):
                warnings.append(f"{day} 归档未通过核验，已排除。")
                continue
            rows.extend(dict(r, obtained_at=fetched, provider="csindex") for r in batch)
            quality.append(dict(date=day, count=len(batch), total_pct=round(sum(r["weight_pct"] for r in batch), 5)))
        archive.update(count=len(rows), status="success" if rows else "no_match")
        db.execute("CREATE TABLE IF NOT EXISTS historical (code TEXT, day TEXT, fetched TEXT, payload TEXT, PRIMARY KEY(code,day))")
        if source != "csindex":
            from quantumn.runtime import model_settings
            token = model_settings().get("TUSHARE_TOKEN") if source == "tushare" else None
            present = {r["date"][:7] for r in quality}
            for left, right in months(start, end):
                if left[:7] in present or left > now.date().isoformat():
                    continue
                saved = db.execute("SELECT fetched,payload FROM historical WHERE code=? AND day BETWEEN ? AND ?",
                                   (code,left,right)).fetchone()
                if not saved and source != "tushare":
                    continue
                attempt = dict(source="tushare", window=[left,right])
                attempts.append(attempt)
                try:
                    if saved and (not refresh or source != "tushare"):
                        stamp, payload = saved
                        batch = json.loads(payload)
                        validate_weights(batch)
                        if any(r["index_code"] != code or not left <= r["date"] <= right for r in batch):
                            raise ValueError("历史归档与请求不一致")
                        attempt.update(cache="hit", obtained_at=stamp)
                    elif source == "tushare" and token:
                        batch = tushare_month(code,left,right,token)
                        stamp = datetime.now(SHANGHAI).isoformat(timespec="seconds")
                        if batch:
                            with db:
                                db.execute("INSERT OR REPLACE INTO historical VALUES (?,?,?,?)",
                                           (code,batch[0]["date"],stamp,json.dumps(batch)))
                        attempt.update(cache="live", obtained_at=stamp)
                    else:
                        attempt.update(status="permission_denied", error="未配置 TUSHARE_TOKEN")
                        warnings.append("历史权重补查需要 TUSHARE_TOKEN 及相应接口权限。")
                        break
                except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
                    attempt.update(status="unavailable", error=type(exc).__name__)
                    warnings.append("历史权重补查或核验失败，已停止后续月份请求。")
                    break
                attempt.update(count=len(batch), status="success" if batch else "no_match")
                if batch:
                    rows.extend(dict(r, obtained_at=stamp) for r in batch)
                    quality.append(dict(date=batch[0]["date"], count=len(batch),
                                        total_pct=round(sum(r["weight_pct"] for r in batch),5)))
    quality.sort(key=lambda r:r["date"])
    rows.sort(key=lambda r:(r["date"], -r["weight_pct"]))
    present = {r["date"][:7] for r in quality}
    gaps = [left[:7] for left,right in months(start,end) if left.endswith("-01")
            and right < now.date().isoformat() and int(right[8:]) == monthrange(int(right[:4]),int(right[5:7]))[1]
            and left[:7] not in present]
    if gaps:
        warnings.append(f"{len(gaps)} 个完整月份没有快照，详见 missing_months。")
    if rows:
        status = "partial" if warnings else "success"
    else:
        status = next((a["status"] for a in attempts if a.get("error")),
                      "outside_coverage" if bounds[0] else "no_match")
        warnings.append("区间内无可用权重快照。不会用其他日期或等权替代。")
    return dict(tool="weights", symbol=symbol, window=[start, end], status=status, attempts=attempts,
                obtained_at=datetime.now(SHANGHAI).isoformat(timespec="seconds"), note=note,
                warnings=warnings, missing_dates=[], missing_months=gaps, count=len(rows), rows=rows, quality=quality)
