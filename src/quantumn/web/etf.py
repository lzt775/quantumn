"""Local dashboard access to the existing ETF commands and stored reports."""
from contextlib import closing
from datetime import date
import os
from quantumn.runtime import ROOT, interpreter
import re
import sqlite3
import subprocess
import sys
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field

from quantumn.data.etf_research import INDEX, ARCHIVE
from quantumn.data.etf_sessions import CALENDAR, last_closed, market_cache
from quantumn.reporting.etf_research import export_run


Feed = Literal["tencent", "eastmoney", "baostock", "funddata", "tushare", "finnhub", "alpha-vantage"]


class ETFRequest(BaseModel):
    question: str = Field(default="", max_length=1200)
    mode: Literal["daily", "deep", "evidence", "review", "compare", "products", "sync"]
    ticker: Literal["588170", "588060", "515050"] = "588170"
    day: date
    start: date | None = None
    feeds: list[Feed] = Field(default_factory=list)
    overseas: list[str] = Field(default_factory=list)
    debate_rounds: int = Field(default=1, ge=1)
    risk_rounds: int = Field(default=1, ge=1)


def latest_day():
    return date.fromisoformat(last_closed())


def etf_router(outputs, jobs, handlers=None):
    router = APIRouter(prefix="/api/etf")
    database = outputs / "etf_research/reports.sqlite3"

    @router.get("/options")
    def options():
        latest = latest_day()

        def available(directory):
            return {p.stem for p in (outputs / directory).glob("????-??-??.json") if p.stem <= latest.isoformat()}

        frozen = available("etf_forward_v1/sessions")
        rebuilt = available("etf_rebuilt/plans") - frozen
        cache = market_cache(outputs)
        recorded = frozen | rebuilt
        missing = [d for d in CALENDAR.read_text().split() if "2026-11-19" <= d <= latest.isoformat() and d not in recorded]
        return {"tickers": list(INDEX), "indices": INDEX, "latest": latest, "default_day": latest,
                "market_day": max(cache["sessions"], default=None), "frozen_day": max(frozen, default=None),
                "missing_dates": missing, "warnings": cache.get("warnings", []),
                "nav_days": {c:max(rows, default=None) for c, rows in cache["nav"].items()},
                "index_days": {c:max(rows, default=None) for c, rows in cache["tracking_index"].items()},
                "minute_day": max(cache["minutes"], default=None),
                "plan_dates": sorted(frozen | rebuilt), "reconstructed_dates": sorted(rebuilt)}

    @router.get("/reports")
    def history(ticker: Literal["588170", "588060", "515050"]):
        if not database.is_file():
            return []
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            return [dict(r) for r in db.execute("SELECT id,ticker,mode,as_of,created_at FROM etf_research "
                         "WHERE ticker=? ORDER BY created_at DESC", (ticker,))]

    @router.get("/reports/{ticker}/{rid}/{kind}")
    def report(ticker: Literal["588170", "588060", "515050"], rid: str, kind: Literal["preview", "markdown", "json"]):
        if not re.fullmatch(r"[a-f0-9]{32}", rid) or not database.is_file():
            raise HTTPException(404, "没有找到这份报告")
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            row = db.execute("SELECT substr(as_of,1,10), mode FROM etf_research WHERE id=? AND ticker=?",
                             (rid, ticker)).fetchone()
        if row is None:
            raise HTTPException(404, "没有找到这份报告")
        day, mode = row
        folder = database.parent / "reports" / f"{day}_{ticker}_{mode}_{rid}"
        md, data = folder / "报告.md", folder / "完整记录.json"
        if not (data if kind == "json" else md).is_file():
            md, data = export_run(database, ticker, rid)
        if kind == "preview":
            return PlainTextResponse(md.read_text(encoding="utf-8"))
        path = md if kind == "markdown" else data
        return FileResponse(path, filename=path.name)

    @router.get("/comparison/{day}")
    def comparison(day: date):
        path = outputs / "etf_research" / f"策略观点对照_{day}.md"
        if not path.is_file():
            raise HTTPException(404, "该日尚无策略对照")
        return PlainTextResponse(path.read_text(encoding="utf-8"))

    @router.post("/jobs", status_code=202)
    def start(req: ETFRequest):
        if req.mode != "products" and (req.day > latest_day() or (req.start and req.start > req.day)):
            raise HTTPException(400, "请选择已收盘的日期，并检查观察区间。")
        if set(req.feeds) & {"finnhub", "alpha-vantage"} and not req.overseas:
            raise HTTPException(400, "海外新闻需要公司代码，例如 NVDA。")
        if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.\-]{0,19}", s) for s in req.overseas):
            raise HTTPException(400, "请检查海外公司代码。")
        try:
            if req.mode == "sync":
                if outputs != (ROOT / "outputs").resolve():
                    raise ValueError("收盘同步使用项目原始三账户目录，当前输出目录与冻结账户不一致")
                cmd = [interpreter("qutumn-qlib", "RD_QLIB_PYTHON"), str(ROOT/"scripts/sync_etf_data.py")]
            elif req.mode == "products":
                cmd = [interpreter("quantum-test", "ETF_PRODUCT_PYTHON"), str(ROOT/"scripts/extract_etf_products.py"),
                       "--archive", str(outputs/ARCHIVE/"etf_three_way_20261117")]
            elif req.mode == "compare":
                cmd = [sys.executable, str(ROOT/"scripts/compare_etf_views.py"), "--date", str(req.day), "--outputs", str(outputs)]
            else:
                cmd = [interpreter("tradingagents-cn", "ETF_RESEARCH_PYTHON"), str(ROOT/"scripts/research_etf.py"),
                       req.ticker, "--mode", req.mode, "--date", str(req.day), "--outputs", str(outputs)]
                if req.start:
                    cmd.extend(["--start", str(req.start)])
                for feed in req.feeds:
                    cmd.extend(["--feed", feed])
                for symbol in req.overseas:
                    cmd.extend(["--overseas", symbol])
                if req.mode == "deep":
                    if req.question:
                        cmd.append("--question=" + req.question)
                    cmd.extend(["--debate-rounds", str(req.debate_rounds), "--risk-rounds", str(req.risk_rounds)])
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

        def run(job_id):
            process = jobs.run_process(job_id, cmd, cwd=ROOT, env=dict(os.environ, PYTHONUTF8="1"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
            if process.returncode:
                lines = process.stderr.strip().splitlines()
                reason = lines[-1] if lines else "请检查数据和运行环境"
                if re.search(r"https?://|api[_-]?key|Bearer|token=", reason, re.I):
                    reason = "数据源或模型请求失败，请检查服务授权和网络连接"
                raise ValueError(reason[:400])
            ids = re.findall(r"^(?:复盘记录 |(?:daily|evidence|deep) \d+ [\d-]+ 记录 )([a-f0-9]{32})", process.stdout, re.M)
            if req.mode in ("daily", "deep", "evidence") and not ids:
                raise ValueError("任务结束，但未返回研究记录编号。")
            message = "已生成"
            if req.mode in ("products", "sync"):
                message = process.stdout.strip()
            elif req.mode == "review":
                notes = [line for line in process.stdout.splitlines() if not line.startswith("复盘记录 ")]
                if ids:
                    notes.insert(0, f"已更新 {len(ids)} 份关联报告。")
                message = "\n".join(notes)
            return {"mode": req.mode, "ticker": req.ticker, "day": req.day.isoformat(), "ids": ids,
                    "message": message}
        return jobs.submit_task(run,etf_task=True,ticker=req.ticker,mode=req.mode)

    if handlers is not None:
        handlers["trading"] = start
    return router
