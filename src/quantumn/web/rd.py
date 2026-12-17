"""Dashboard adapter for the local RD-Agent experiment and parity entry points."""
import argparse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import json
import os
import re
import subprocess
import sys
import tomllib
from threading import Lock
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
import psutil

from quantumn.runtime import ROOT, interpreter
from quantumn.rd_options import ResearchOptions
from quantumn.rd_history import RUN_ID, checkpoint
from quantumn.rd_resume import partial_checkpoint, runner_exited, manager_checkpoint, design_checkpoint
from quantumn.research_followups import evidence_brief
from quantumn.web.rd_progress import snapshot as research_progress
from quantumn.web.rd_timeline import timeline
from quantumn.web.rd_pause import identity, pause_tree, resume_tree


def research_window():
    try:
        import quantumn.strategies.etf_research_window as etf_research_window
    except ModuleNotFoundError as exc:
        if exc.name != "quantumn.strategies.etf_research_window":
            raise
        raise HTTPException(503, "本机缺少 ETF 研究日期模块，请同步 etf_research_window.py") from exc
    return etf_research_window


Kind = Literal["explore", "replay", "fin_quant"]
FOLDERS = {"explore": "rdagent_exploration", "replay": "rdagent_etf", "fin_quant": "rdagent_fin_quant"}
LAUNCHERS = {"explore": "explore_etf.py", "replay": "rdagent_etf_parity.py", "fin_quant": "run_rd_quant.py"}
FILES = {"report": "报告.md", "chart": "validation/comparison.png", "parity": "daily_parity.csv"}


class ResearchRequest(BaseModel):
    analyst_workers: int = Field(default=3, ge=1, le=7)
    factor_workers: int = Field(default=2, ge=1, le=8)
    planner: Literal["native","deepagents"] = "native"
    opening_gap: bool = False
    resume_from: str | None = None
    resume_stage: Literal["0_direct_exp_gen","1_coding","2_running","3_feedback","4_record"] | None = None
    research_from: str | None = None
    recheck_trading_from: str | None = None
    design_from: str | None = None
    use_history: bool = False
    training: ResearchOptions = Field(default_factory=ResearchOptions)
    mode: Kind = "explore"
    question: str = Field(default="", max_length=1200)
    rounds: int = Field(default=1, ge=1)
    strategy_mode: Literal["joint", "reports"] = "joint"
    trading_review: bool = False
    ticker: Literal["588170", "588060", "515050"] | None = None
    cutoff: date | None = None
    end: date | None = None
    report_as_of: date | None = None
    market: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")
    symbols: list[str] = Field(default_factory=list)


def read(path, default=None):
    try:
        return json.loads(path.read_bytes())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def persist_stop(folder):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "cancelled").touch()
    path = folder / "run.json"
    meta = read(path)
    if not isinstance(meta, dict) or meta.get("status") == "cancelled":
        return
    meta.update(status="cancelled", stopped_at=datetime.now(timezone.utc).isoformat(),
                last_recorded_stage=meta.get("stage"), stage="已停止")
    tmp = folder / "stopped.tmp"
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def saved_query_batches(meta):
    rounds = meta.get("research_rounds") or []
    if meta.get("protocol_type") == "opening_gap" and len(rounds) == 1:
        current = rounds[0]
        search = current.get("rd_search", {})
        if current.get("research_signature") and current.get("rd_queries") and not search.get("stop"):
            return search.get("batches", 0)
    return 0


def describe(folder, mode, *, detail=False):
    meta = read(folder / "run.json", {})
    protocol = read(folder / "protocol.json", {})
    if (folder / "cancelled").is_file():
        meta.update(status="cancelled", last_recorded_stage=meta.get("last_recorded_stage") or meta.get("stage"), stage="已停止")
    item = dict(id=folder.name, mode=mode, status=meta.get("status", "unfinished"), ticker=protocol.get("ticker"),
                question=protocol.get("question", ""), parity_mode=meta.get("mode"),
                strategy_mode=protocol.get("strategy_mode", "registered" if protocol.get("source_plan") else "independent"))
    if mode == "fin_quant":
        item.update(strategy_mode=meta.get("strategy_mode", "independent"), question=meta.get("question", ""),
                    ticker=meta.get("ticker"), market=meta.get("market", "csi300"))
    if not detail:
        return item
    if mode == "fin_quant":
        saved = checkpoint(folder)
        rounds = meta.get("research_rounds") or []
        for rnd in rounds:
            for query in [*rnd.get("trading_queries", []), *rnd.get("rd_queries", [])]:
                info = evidence_brief(query.get("result"))
                query["receipt_coverage"] = {key: info[key] for key in (
                    "series", "aligned", "high_opens", "window", "source_window", "access",
                    "rows_count", "events_count", "holdings_count", "matched", "gap", "truncated",
                    "returned_sessions", "available_sessions", "requested_window") if key in info}
        if (meta.get("status") == "failed" and rounds and
                meta.get("stage") == "TradingAgents-CN 研究图 · research_manager_v2"):
            # Earlier versions saved the terminal manager review only in the trace.
            team = rounds[-1].get("trading_team", {})
            review_path = folder / "trace" / "trading_fact_reviews.jsonl"
            if review_path.is_file() and not team.get("research_audit", {}).get("fact_reviews", {}).get("research_manager_v2"):
                with review_path.open(encoding="utf-8") as stream:
                    for line in stream:
                        try:
                            review = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if review.get("role") == "research_manager_v2" and review.get("unresolved"):
                            team.setdefault("research_audit", {}).setdefault("fact_reviews", {})["research_manager_v2"] = [review]
        if meta.get("protocol_type") == "opening_gap" and meta.get("periods", {}).get("train") and not any(
            q["request"]["tool"] == "auction_segments" for rnd in meta.get("research_rounds", [])
            for q in rnd.get("trading_queries", [])
        ) and (folder / "gap_sessions.json").is_file() and (folder / "provider/calendars/day.txt").is_file():
            from quantumn.auction_evidence import auction_segments
            meta["archived_auction_check"] = auction_segments(folder / "provider", {
                "symbol": "SH" + meta["ticker"], "window": meta["periods"]["train"]})
        for proposal in [meta.get("partner_proposal"), *(r.get("proposal") for r in meta.get("research_rounds", []))]:
            if proposal and isinstance(proposal.get("idea"), str):
                proposal["idea"] = proposal["idea"].rsplit("</think>", 1)[-1].strip()
        return {**item, **meta, "checkpoint_round": int(saved.parent.name)+1 if saved else None,
                "saved_query_batches": 0 if saved else saved_query_batches(meta),
                "progress": research_progress(folder), "files": []}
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
                cutoff=protocol.get("cutoff"), end=protocol.get("end"),
                trading_evidence=protocol.get("trading_evidence"), registered_at=plan.get("registered_at"),
                abstention_reason=plan.get("abstention_reason"),
                validation=read(folder / "validation/metrics.json", []), decision=last_review, ideas=ideas,
                independent=read(folder / "trading_review.json"), trading_review=protocol.get("trading_review", False),
                rows=meta.get("rows_by_ticker", {}), mismatches=meta.get("mismatches"),
                elapsed=meta.get("seconds", meta.get("elapsed_seconds")), files=[k for k,v in FILES.items() if (folder/v).is_file()])
    if mode == "replay" and (folder / "expression.txt").is_file():
        item["expression"] = (folder / "expression.txt").read_text(encoding="utf-8")
    return item


def rd_router(outputs, jobs, base_config, handlers=None):
    router = APIRouter(prefix="/api/rd")
    controls = Lock()

    def directory(mode, rid):
        if not RUN_ID.fullmatch(rid):
            raise HTTPException(404, "无此实验")
        folder = outputs / FOLDERS[mode] / rid
        if not folder.is_dir():
            raise HTTPException(404, "无此实验")
        return folder

    def external_runner(mode, folder):
        identity = read(folder / "runner.json", {})
        if not identity or (folder/"cancelled").exists():
            return None
        try:
            proc = psutil.Process(identity["pid"])
            if proc.create_time() != identity["started"] or not proc.name().lower().startswith("python"):
                return None
            args = proc.cmdline()
            cwd = Path(identity["cwd"])
            args = args[1:]
            if args[:2] == ["-X","utf8"]:
                args=args[2:]
            while args and args[0] in ("-u", "-B", "-O", "-OO"):
                args = args[1:]
            if (cwd / args[0]).resolve() != (ROOT / "scripts" / LAUNCHERS[mode]).resolve():
                return None
            parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False, exit_on_error=False)
            parser.add_argument("--output-dir")
            options, _ = parser.parse_known_args(args[1:])
            if options.output_dir and (cwd / options.output_dir).resolve() == folder.resolve():
                return proc
            if not options.output_dir and mode != "fin_quant" and Path(proc.cwd()).resolve() == folder.resolve():
                return proc
        except (psutil.Error, OSError, ValueError, KeyError, IndexError, TypeError, argparse.ArgumentError):
            pass
        return None

    def control_state(item, folder, task):
        proc = None
        if task:
            item.update(status=task["status"], managed=True)
            if not folder.is_dir():
                item["strategy_mode"] = task["strategy_mode"]
            if pid := jobs.running_pid(task["id"]):
                try:
                    proc = psutil.Process(pid)
                except psutil.NoSuchProcess:
                    pass
        elif item["status"] in ("running", "unfinished", "incomplete"):
            proc = external_runner(item["mode"], folder)
            if not proc and item["status"]=="running" and runner_exited(folder):
                item.update(status="failed", error="研究进程已退出，已保留退出前写入的检查点。")
        paused = read(folder / "paused.json", {})
        if proc:
            item["status"] = "paused" if paused.get("root") == identity(proc) else "running"
        item.update(can_stop=bool(proc or task and task["status"] in ("queued", "running")),
                    can_pause=bool(proc and folder.is_dir() and item["status"] == "running"),
                    can_resume=bool(proc and item["status"] == "paused"))
        return proc, paused

    @router.get("/runs")
    def history():
        rows = [describe(path, mode) for mode, name in FOLDERS.items()
                for path in (outputs / name).glob("*") if path.is_dir() and RUN_ID.fullmatch(path.name)]
        existing = {(r["mode"],r["id"]) for r in rows}
        active = jobs.active_rd_jobs()
        for (mode,rid), task in active.items():
            if (mode,rid) not in existing:
                rows.append(dict(mode=mode,id=rid,status=task["status"],strategy_mode=task["strategy_mode"]))
        with controls:
            for row in rows:
                mode, rid = row["mode"], row["id"]
                control_state(row, outputs / FOLDERS[mode] / rid, active.get((mode, rid)))
        return sorted(rows, key=lambda r: (r["id"][:15], r["id"]), reverse=True)

    @router.get("/calendar")
    def calendar():
        window = research_window()
        sessions = window.account_sessions(outputs)
        return dict(sessions=sessions, cutoff=window.DEFAULT_CUTOFF, end=sessions[-1] if sessions else window.DEFAULT_END)

    @router.get("/markets")
    def markets():
        settings = tomllib.loads(base_config.read_text(encoding="utf-8"))
        path = base_config.parent.parent / settings["paths"]["data_dir"] / "instruments"
        return sorted(p.stem for p in path.glob("*.txt") if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", p.stem))

    @router.get("/runs/explore/{rid}/rounds/{number}/{artifact}")
    def round_artifact(rid: str, number: int, artifact: Literal["trading", "rd_queries", "plan", "review"]):
        if not 1 <= number <= 3:
            raise HTTPException(404, "无此轮次")
        name = {"trading": "trading_idea.json", "rd_queries": "rd_queries.json", "plan": "plan.json", "review": "review.json"}[artifact]
        path = directory("explore", rid) / f"round-{number}" / name
        if not path.is_file():
            raise HTTPException(404, "本轮尚无该记录")
        return FileResponse(path, media_type="application/json")

    @router.get("/runs/fin_quant/{rid}/reviews/{number}")
    def review_archive(rid: str, number: int):
        path = directory("fin_quant",rid)/"reviews"/f"{number}.json"
        if number < 1 or not path.is_file():
            raise HTTPException(404,"本轮评审尚未导出")
        return FileResponse(path,media_type="application/json",filename=f"{rid}-round-{number}.json")

    @router.get("/runs/{mode}/{rid}")
    def result(mode: Kind, rid: str):
        task = jobs.active_rd_jobs().get((mode, rid))
        folder = outputs/FOLDERS[mode]/rid if task else directory(mode, rid)
        result = describe(folder, mode, detail=True)
        with controls:
            control_state(result, folder, task)
        if mode == "fin_quant":
            from quantumn.rd_archive import holdout_summary, evidence_status
            if result.get("status") in ("failed","cancelled") and result.get("freeze_status")=="running":
                result["freeze_status"]="failed"
            frozen = result.get("frozen_evaluation") or {}
            for n, row in enumerate(result.get("experiments",[]),1):
                if row.get("account"):
                    row["verification"] = evidence_status(row["account"])
                if frozen.get("round")==n:
                    row["holdout"] = holdout_summary(frozen)
                    row["holdout_status"] = evidence_status(row["holdout"])
                if (folder/"reviews"/f"{n}.json").is_file():
                    row["archive_url"] = f"/api/rd/runs/fin_quant/{rid}/reviews/{n}"
            result["timeline"] = timeline(folder, result)
            result["can_recheck_manager"]=manager_checkpoint(result)
            result["can_resume_design"]=design_checkpoint(folder,result)
            saved = partial_checkpoint(folder,result)
            if saved and not (result["can_stop"] or result["can_resume"]):
                result["timeline"]["resume_stage"] = saved.name
        return result

    @router.post("/runs/{mode}/{rid}/stop")
    def stop_run(mode: Kind, rid: str):
        with controls:
            return stop_selected(mode, rid)

    def stop_selected(mode, rid):
        task = jobs.active_rd_jobs().get((mode, rid))
        if task:
            try:
                return jobs.cancel(task["id"])
            except RuntimeError as exc:
                raise HTTPException(409, str(exc)) from exc
        folder = directory(mode, rid)
        item = describe(folder, mode)
        proc, _ = control_state(item, folder, None)
        if proc is None:
            raise HTTPException(409, "该实验没有可中断的研究进程")
        children=[]
        try:
            children = proc.children(recursive=True)
            proc.suspend()
            try:
                children = list(set(children + proc.children(recursive=True)))
                for child in reversed(children):
                    try:
                        child.kill()
                    except psutil.NoSuchProcess:
                        pass
                proc.kill()
            finally:
                if proc.is_running():
                    try:
                        proc.resume()
                    except psutil.NoSuchProcess:
                        pass
            _, alive = psutil.wait_procs([proc, *children], timeout=5)
            if alive:
                raise HTTPException(409, "仍有进程未退出，请核对任务状态")
        except psutil.Error as exc:
            if not runner_exited(folder) or any(child.is_running() for child in children):
                raise HTTPException(409, "进程状态已变化，请刷新实验") from exc
        persist_stop(folder)
        return {"status": "cancelled"}

    @router.post("/runs/{mode}/{rid}/{action}")
    def pause_or_resume(mode: Kind, rid: str, action: Literal["pause", "resume"]):
        folder = directory(mode, rid)
        with controls:
            task = jobs.active_rd_jobs().get((mode, rid))
            item = describe(folder, mode)
            proc, paused = control_state(item, folder, task)
            if not proc:
                raise HTTPException(409, "该实验没有可暂停或继续的研究进程")
            marker = folder / "paused.json"
            try:
                if action == "pause" and item["status"] != "paused":
                    if proc.status() == psutil.STATUS_STOPPED:
                        raise HTTPException(409, "进程已由其他工具挂起")
                    pause_tree(proc, marker)
                elif action == "resume" and item["status"] == "paused":
                    resume_tree(proc, paused, marker)
            except (psutil.Error, OSError) as exc:
                raise HTTPException(409, "进程状态已变化或控制失败，请刷新实验后重试") from exc
            return {"status": "paused" if action == "pause" else "running"}

    @router.get("/runs/{mode}/{rid}/files/{name}")
    def artifact(mode: Kind, rid: str, name: Literal["report", "chart", "parity"]):
        path = directory(mode, rid) / FILES[name]
        if not path.is_file():
            raise HTTPException(404, "本次实验没有生成该文件")
        return FileResponse(path, filename=None if name == "chart" else path.name)

    @router.post("/jobs", status_code=202)
    def submit(req: ResearchRequest):
        if req.planner != "native" and req.mode != "fin_quant":
            raise HTTPException(422, "深度规划仅支持 fin_quant")
        if req.recheck_trading_from or req.design_from:
            key="design_from" if req.design_from else "recheck_trading_from"
            previous=getattr(req,key)
            if req.mode!="fin_quant" or req.model_fields_set-{"mode",key}:
                raise HTTPException(422,"调查恢复沿用来源设置")
            source=directory("fin_quant",previous)
            original=read(source/"run.json",{})
            available=design_checkpoint(source,original) if req.design_from else manager_checkpoint(original)
            if not available or external_runner("fin_quant",source) or ("fin_quant",previous) in jobs.active_rd_jobs():
                raise HTTPException(409,"来源实验未停止或没有可复用的调查记录")
            req.factor_workers=original.get("workers",{}).get("factors",2)
            req.analyst_workers=original.get("workers",{}).get("analysts",3)
        if req.research_from:
            if req.mode != "fin_quant" or req.model_fields_set - {"mode","research_from"}:
                raise HTTPException(422, "恢复查数批次沿用原实验的设置与轮数")
            source = directory("fin_quant", req.research_from)
            if (not saved_query_batches(read(source / "run.json", {})) or checkpoint(source)
                    or external_runner("fin_quant", source) or ("fin_quant",req.research_from) in jobs.active_rd_jobs()):
                raise HTTPException(409, "来源实验仍在运行或没有可恢复的查数批次")
        if req.opening_gap and (req.mode != "fin_quant" or req.ticker != "588170"
                                or req.market or req.symbols or req.training.direction != "factor"
                                or req.training.model_dump(exclude_defaults=True).keys() - {"direction", "trainer", "tuning", "compare","sizing","study"}):
            raise HTTPException(422, "竞价专项需要 588170 官方因子研究和固定评估区间")
        if (req.resume_from or req.use_history) and req.mode != "fin_quant":
            raise HTTPException(422, "续跑和历史经验用于官方 RD 研究")
        if req.resume_stage and not req.resume_from:
            raise HTTPException(422, "阶段恢复需要来源实验")
        if req.resume_from:
            if req.model_fields_set - {"resume_from","mode","rounds","resume_stage"}:
                raise HTTPException(422, "续跑沿用原实验设置，只需指定追加轮数")
            source = directory("fin_quant", req.resume_from)
            if req.resume_stage:
                if req.rounds != 1:
                    raise HTTPException(422,"阶段恢复只补完当前轮，归档后可单独追加轮次")
                selected_checkpoint = partial_checkpoint(source,read(source/"run.json",{}))
                if (not selected_checkpoint or selected_checkpoint.name!=req.resume_stage
                        or external_runner("fin_quant",source) or ("fin_quant",req.resume_from) in jobs.active_rd_jobs()):
                    raise HTTPException(409, "来源仍在运行或阶段检查点已变化，请刷新实验")
            else:
                selected_checkpoint = checkpoint(source)
            if selected_checkpoint is None:
                raise HTTPException(409, "此实验尚无已归档轮次")
        if req.mode != "fin_quant" and req.rounds > 3:
            raise HTTPException(422, "规则探索和回放最多支持三轮")
        try:
            req.training.check_scope(req.mode, req.ticker)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if req.symbols:
            if req.mode != "fin_quant" or req.market or req.ticker or any(not re.fullmatch(r"[A-Z]{2}\d{6}", s) for s in req.symbols):
                raise HTTPException(422, "通用官方研究可填写交易所前缀和六位代码，例如 SH600000")
            provider = base_config.parent.parent / tomllib.loads(base_config.read_text(encoding="utf-8"))["paths"]["data_dir"]
            listing = provider / "instruments/all.txt"
            available = {line.split()[0].upper() for line in listing.read_text().splitlines() if line.strip()} if listing.is_file() else set()
            missing = set(req.symbols) - available
            if missing:
                raise HTTPException(422, "本地 Qlib 行情缺少 " + "、".join(sorted(missing)))
        if req.market and (req.mode != "fin_quant" or req.ticker or req.market not in markets()):
            raise HTTPException(422, "请选择本地 Qlib 数据中的研究池")
        if req.mode == "replay" and req.ticker:
            raise HTTPException(422, "公式回放使用冻结的三只 ETF")
        if req.mode != "explore" and (req.cutoff or req.end or req.report_as_of):
            raise HTTPException(422, "ETF 日期和标的选项只用于 ETF 策略探索")
        if req.report_as_of and (req.strategy_mode != "reports" or req.report_as_of > datetime.now(timezone(timedelta(hours=8))).date()):
            raise HTTPException(422, "报告截止日须为今天或更早，且只用于报告提案")
        if req.cutoff or req.end:
            if req.strategy_mode == "reports":
                raise HTTPException(422, "报告提案不使用历史回测区间")
            try:
                window = research_window()
                sessions = window.account_sessions(outputs)
                end = req.end or (sessions[-1] if sessions else window.DEFAULT_END)
                window.validate_window(sessions, str(req.cutoff or window.DEFAULT_CUTOFF), str(end))
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
        if req.strategy_mode == "reports" and (req.mode != "explore" or req.trading_review or req.rounds != 1):
            raise HTTPException(422, "根据最新报告登记限三只 ETF、一个候选，收益需在登记后检验")
        rid = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ_") + uuid4().hex[:8]
        folder = outputs / FOLDERS[req.mode] / rid
        try:
            python = interpreter("rdagent-etf", "RD_AGENT_PYTHON")
            if req.mode == "fin_quant":
                cmd = [python, str(ROOT/"scripts/run_rd_quant.py"), "--rounds", str(req.rounds),
                       "--config", str(base_config), "--question=" + req.question.strip(), "--strategy-mode", req.strategy_mode]
                if req.planner == "deepagents":
                    cmd.extend(["--planner", req.planner])
                if req.ticker:
                    cmd.extend(["--etf", req.ticker])
                if req.opening_gap:
                    cmd.append("--opening-gap")
                if req.research_from:
                    cmd.extend(["--research-from", req.research_from])
                if req.recheck_trading_from:
                    cmd.extend(["--recheck-trading-from",req.recheck_trading_from])
                if req.design_from:
                    cmd.extend(["--design-from",req.design_from])
                if req.market:
                    cmd.extend(["--market", req.market])
                if req.training.model_dump(exclude_defaults=True):
                    cmd.extend(["--training-options", req.training.model_dump_json()])
                if req.use_history:
                    cmd.append("--use-history")
                if req.resume_from:
                    cmd.extend(["--resume-from", req.resume_from, "--checkpoint-round", str(int(selected_checkpoint.parent.name)+1)])
                    if req.resume_stage:
                        cmd.extend(["--resume-stage", req.resume_stage])
                if req.symbols:
                    cmd.extend(["--symbols", *dict.fromkeys(req.symbols)])
                cmd.extend(["--trading-python", interpreter("tradingagents-cn", "ETF_RESEARCH_PYTHON")])
            elif req.mode == "explore":
                cmd = [python, str(ROOT/"scripts/explore_etf.py"), "--rounds", str(req.rounds),
                       "--simulator-python", sys.executable, "--strategy-mode", req.strategy_mode]
                for flag, value in (("--ticker", req.ticker), ("--cutoff", req.cutoff), ("--end", req.end),
                                    ("--report-as-of", req.report_as_of)):
                    if value:
                        cmd.extend([flag, str(value)])
                if question := req.question.strip():
                    cmd.append("--question=" + question)
                if req.strategy_mode in ("joint", "reports") or req.trading_review:
                    cmd.extend(["--trading-python", interpreter("tradingagents-cn", "ETF_RESEARCH_PYTHON")])
                if req.trading_review:
                    cmd.append("--trading-review")
            else:
                cmd = [python, str(ROOT/"scripts/rdagent_etf_parity.py"), "--replay",
                       str(ROOT/"configs/etf_close_location_5.txt"), "--as-of", "2026-11-20"]
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        if req.mode != "replay" and req.strategy_mode in ("joint", "reports"):
            cmd.extend(["--reports-db", str(outputs / "etf_research/reports.sqlite3")])
        cmd.extend(["--output-dir", str(folder)])

        def run(job_id):
            environment = dict(os.environ, PYTHONUTF8="1", QUANTUMN_ANALYST_WORKERS=str(req.analyst_workers),
                               QUANTUMN_FACTOR_WORKERS=str(req.factor_workers))
            process = jobs.run_process(job_id, cmd, cwd=ROOT, env=environment, stdin=subprocess.DEVNULL,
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

        def mark_cancelled():
            persist_stop(folder)

        return jobs.submit_task(run, on_cancel=mark_cancelled, mode=req.mode, run_id=rid, strategy_mode=req.strategy_mode)

    if handlers is not None:
        handlers["rd"] = submit
    return router
