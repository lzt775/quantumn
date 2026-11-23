"""Dashboard adapter for the local RD-Agent experiment and parity entry points."""
from datetime import datetime, timezone
import json
import os
import re
import subprocess
import sys
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from quantumn.web.etf import ROOT, interpreter

Kind = Literal["explore", "replay", "fin_quant"]
FOLDERS = {"explore": "rdagent_exploration", "replay": "rdagent_etf", "fin_quant": "rdagent_fin_quant"}
FILES = {"report": "报告.md", "chart": "validation/comparison.png", "parity": "daily_parity.csv"}
RUN_ID = re.compile(r"\d{8}T\d{6}(?:\d{6})?Z(?:_[a-f0-9]{8})?")


class ResearchRequest(BaseModel):
    mode: Kind = "explore"
    question: str = Field(default="", max_length=1200)
    rounds: int = Field(default=1, ge=1, le=3)
    strategy_mode: Literal["joint", "independent"] = "joint"
    trading_review: bool = False


def read(path, default=None):
    try:
        return json.loads(path.read_bytes())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def describe(folder, mode, *, detail=False):
    meta = read(folder / "run.json", {})
    protocol = read(folder / "protocol.json", {})
    item = dict(id=folder.name, mode=mode, status=meta.get("status", "unfinished"),
                question=protocol.get("question", ""), parity_mode=meta.get("mode"),
                strategy_mode=protocol.get("strategy_mode", "registered" if protocol.get("source_plan") else "independent"))
    if mode == "fin_quant":
        item.update(strategy_mode=meta.get("strategy_mode", "independent"), question=meta.get("question", ""))
    if not detail:
        return item
    if mode == "fin_quant":
        return {**item, **meta, "files": []}
    plan = read(folder / "plan.json", {})
    rounds = sorted(folder.glob("round-*/plan.json"))
    developments = []
    candidates = []
    for path in rounds:
        candidates.extend(read(path, {}).get("candidates", []))
        rows = read(path.parent / "development/metrics.json", [])
        developments.extend(rows if not developments else [r for r in rows if r["id"] != "baseline"])
    last_review = read(rounds[-1].parent / "review.json", {}) if rounds else {}
    ideas = {}
    for path in sorted(folder.glob("round-*/trading_idea.json")):
        suggestion = read(path, {})
        if suggestion.get("idea"):
            ideas["F" + path.parent.name.split("-")[-1]] = suggestion["idea"]
    item.update(candidates=plan.get("candidates", candidates), development=developments,
                validation=read(folder / "validation/metrics.json", []), decision=last_review, ideas=ideas,
                independent=read(folder / "trading_review.json"), trading_review=protocol.get("trading_review", False),
                rows=meta.get("rows_by_ticker", {}), mismatches=meta.get("mismatches"),
                elapsed=meta.get("seconds", meta.get("elapsed_seconds")), files=[k for k,v in FILES.items() if (folder/v).is_file()])
    if mode == "replay" and (folder / "expression.txt").is_file():
        item["expression"] = (folder / "expression.txt").read_text(encoding="utf-8")
    return item


def rd_router(outputs, jobs, base_config):
    router = APIRouter(prefix="/api/rd")

    def directory(mode, rid):
        if not RUN_ID.fullmatch(rid):
            raise HTTPException(404, "无此实验")
        folder = outputs / FOLDERS[mode] / rid
        if not folder.is_dir():
            raise HTTPException(404, "无此实验")
        return folder

    @router.get("/runs")
    def history():
        rows = [describe(path, mode) for mode, name in FOLDERS.items()
                for path in (outputs / name).glob("*") if path.is_dir() and RUN_ID.fullmatch(path.name)]
        return sorted(rows, key=lambda r: (r["id"][:15], r["id"]), reverse=True)

    @router.get("/runs/{mode}/{rid}")
    def result(mode: Kind, rid: str):
        return describe(directory(mode, rid), mode, detail=True)

    @router.get("/runs/{mode}/{rid}/files/{name}")
    def artifact(mode: Kind, rid: str, name: Literal["report", "chart", "parity"]):
        path = directory(mode, rid) / FILES[name]
        if not path.is_file():
            raise HTTPException(404, "本次实验没有生成该文件")
        return FileResponse(path, filename=None if name == "chart" else path.name)

    @router.post("/jobs", status_code=202)
    def submit(req: ResearchRequest):
        rid = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ_") + uuid4().hex[:8]
        folder = outputs / FOLDERS[req.mode] / rid
        try:
            python = interpreter("rdagent-etf", "RD_AGENT_PYTHON")
            if req.mode == "fin_quant":
                cmd = [python, str(ROOT/"scripts/run_rd_quant.py"), "--rounds", str(req.rounds),
                       "--config", str(base_config), "--question=" + req.question.strip(), "--strategy-mode", req.strategy_mode]
                if req.strategy_mode == "joint":
                    cmd.extend(["--trading-python", interpreter("tradingagents-cn", "ETF_RESEARCH_PYTHON")])
            elif req.mode == "explore":
                cmd = [python, str(ROOT/"scripts/explore_etf.py"), "--rounds", str(req.rounds),
                       "--simulator-python", sys.executable, "--strategy-mode", req.strategy_mode]
                if question := req.question.strip():
                    cmd.append("--question=" + question)
                if req.strategy_mode == "joint" or req.trading_review:
                    cmd.extend(["--trading-python", interpreter("tradingagents-cn", "ETF_RESEARCH_PYTHON")])
                if req.trading_review:
                    cmd.append("--trading-review")
            else:
                cmd = [python, str(ROOT/"scripts/rdagent_etf_parity.py"), "--replay",
                       str(ROOT/"configs/etf_close_location_5.txt"), "--as-of", "2026-11-20"]
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        cmd.extend(["--output-dir", str(folder)])

        def run():
            process = subprocess.run(cmd, cwd=ROOT, env=dict(os.environ, PYTHONUTF8="1"), stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if process.returncode:
                if req.mode == "fin_quant":
                    record = read(folder / "run.json", {})
                    raise ValueError(f"{record.get('stage', '启动官方运行器')}阶段中断。{record.get('error', '')}")
                status = read(folder / "run.json", {}).get("status")
                if status not in ("mismatch", "no_valid_candidate", "review_failed"):
                    stage = read(folder / "run.json", {}).get("last_stage", "启动或因子回放")
                    raise ValueError(f"{stage}阶段中断。已保存的公式和指标可在实验记录中查看。")
            return {"mode": req.mode, "run_id": rid}

        return dict(jobs.submit_task(run), mode=req.mode, run_id=rid)

    return router
