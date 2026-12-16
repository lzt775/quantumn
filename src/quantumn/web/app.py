"""FastAPI entry point for the local research dashboard."""

from __future__ import annotations

import argparse
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from quantumn.web.service import ArtifactStore, ExperimentInput, JobManager
from quantumn.web.etf import ETFRequest, etf_router
from quantumn.web.rd import ResearchRequest, rd_router
from quantumn.orchestration.router import Request, plan
from quantumn.web.investigations import Investigations
from quantumn.runtime import components
from quantumn.tools.market import catalog, query


STATIC_DIR = Path(__file__).parent / "static"


def create_app(base_config: Path = Path("configs/research.toml")) -> FastAPI:
    store = ArtifactStore(base_config)
    jobs = JobManager(store)
    app = FastAPI(title="Quantumn Research Lab", version="0.1.0")
    app.state.store = store
    app.state.jobs = jobs
    investigations = Investigations(store,jobs)
    app.get("/api/investigations/{rid}")(investigations.detail)
    app.get("/api/investigations/{rid}/receipts/{key}")(investigations.evidence)
    app.post("/api/investigations/{rid}/pause")(investigations.pause)
    app.post("/api/investigations/{rid}/resume",status_code=202)(investigations.resume)
    handlers = {}
    app.include_router(etf_router(store.output_root.resolve(), jobs, handlers))
    app.include_router(rd_router(store.output_root.resolve(), jobs, base_config.resolve(), handlers))

    @app.post("/api/research/plan")
    def preview(req: Request) -> dict:
        try:
            return plan(req)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post("/api/research/jobs", status_code=202)
    def research_job(req: Request) -> dict:
        from quantumn.orchestration.graph import execute
        route = preview(req)
        if route["engine"] == "deepagents":
            return investigations.start(req)

        def dispatch(item):
            if item["engine"] == "rd":
                return handlers["rd"](ResearchRequest(
                    mode="fin_quant", question=req.question, rounds=req.rounds, planner=item["planner"], **item["scope"],
                    opening_gap=item["opening_gap"],
                    training={"direction": "factor"} if item["opening_gap"] else {}))
            return handlers["trading"](ETFRequest(
                mode="deep", ticker=item["symbol"][2:], question=req.question,
                start=req.start, day=req.end, feeds=["tencent","eastmoney"]))

        def run(job_id):
            def progress(label):
                with jobs.lock:
                    job = jobs.jobs[job_id]
                    if job["status"] == "stopping":
                        raise InterruptedError("已停止后续查询")
                    job["stage"] = label
            return execute(store.config.data_dir, req, route, dispatch, progress)

        if route["engine"] == "tools":
            return jobs.submit_task(run, plan=route)
        return dict(execute(store.config.data_dir, req, route, dispatch, None)["job"], plan=route)

    @app.get("/tools", include_in_schema=False)
    def tools_home() -> FileResponse:
        return FileResponse(STATIC_DIR / "tools.html")

    @app.get("/api/tools")
    def tools_catalog() -> dict:
        return dict(tools=catalog(), components=list(components()))

    @app.get("/api/documents/{document_id}")
    def original(document_id: str, page: int = Query(1, ge=1)) -> dict:
        from quantumn.data.source_documents import read_document
        try:
            return read_document(store.config.data_dir, document_id, page)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.get("/api/tools/{tool}")
    def run_tool(tool: str, symbol: str, start: str, end: str, source: str = "auto", refresh: bool = False) -> dict:
        try:
            return query(store.config.data_dir, tool, symbol, start, end, source, refresh=refresh)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.get("/rd", include_in_schema=False)
    def rd_home() -> FileResponse:
        return FileResponse(STATIC_DIR / "rd.html")

    @app.get("/etf", include_in_schema=False)
    def etf_home() -> FileResponse:
        return FileResponse(STATIC_DIR / "etf.html")

    @app.get("/api/meta")
    def meta() -> dict:
        return store.meta()

    @app.get("/api/comparisons")
    def comparisons() -> list[dict]:
        return store.list_comparisons()

    @app.get("/api/comparisons/{identifier}")
    def comparison(identifier: str) -> dict:
        try:
            return store.comparison(identifier)
        except FileNotFoundError:
            raise HTTPException(404, "comparison not found") from None

    @app.get("/api/runs/{identifier}")
    def run(identifier: str) -> dict:
        try:
            return store.run(identifier)
        except FileNotFoundError:
            raise HTTPException(404, "run not found") from None

    @app.get("/api/runs/{identifier}/tables/{kind}")
    def table(
        identifier: str, kind: str,
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
        day: str | None = None,
    ) -> dict:
        try:
            return store.table(identifier, kind, limit=limit, offset=offset, day=day)
        except FileNotFoundError:
            raise HTTPException(404, "run not found") from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.get("/api/runs/{identifier}/download/{kind}")
    def download(identifier: str, kind: str) -> FileResponse:
        try:
            path = store.download(identifier, kind)
            return FileResponse(path, filename=path.name, media_type="text/csv")
        except FileNotFoundError:
            raise HTTPException(404, "file not found") from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/jobs", status_code=202)
    def start_job(request: ExperimentInput) -> dict:
        try:
            return jobs.submit(request)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/jobs/{job_id}/stop")
    def stop_job(job_id: str) -> dict:
        try:
            return jobs.cancel(job_id)
        except KeyError:
            raise HTTPException(404, "任务不存在") from None
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from None

    @app.get("/api/jobs/{job_id}")
    def job(job_id: str) -> dict:
        try:
            return jobs.get(job_id)
        except KeyError:
            raise HTTPException(404, "job not found") from None

    @app.get("/api/usage/{run_id}")
    def usage(run_id: str) -> dict:
        from quantumn.model_gateway import usage_report
        return usage_report(store.output_root / "telemetry/calls.sqlite3",run_id)

    @app.get("/", include_in_schema=False)
    def home() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    app.mount("/assets", StaticFiles(directory=STATIC_DIR), name="assets")
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local Quantumn research dashboard")
    parser.add_argument("--config", type=Path, default=Path("configs/research.toml"))
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    import uvicorn

    uvicorn.run(create_app(args.config), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
