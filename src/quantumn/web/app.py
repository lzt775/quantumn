"""FastAPI entry point for the local research dashboard."""

from __future__ import annotations

import argparse
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from quantumn.web.service import ArtifactStore, ExperimentInput, JobManager
from quantumn.web.etf import etf_router
from quantumn.web.rd import rd_router


STATIC_DIR = Path(__file__).parent / "static"


def create_app(base_config: Path = Path("configs/research.toml")) -> FastAPI:
    store = ArtifactStore(base_config)
    jobs = JobManager(store)
    app = FastAPI(title="Quantumn Research Lab", version="0.1.0")
    app.state.store = store
    app.state.jobs = jobs
    app.include_router(etf_router(store.output_root.resolve(), jobs))
    app.include_router(rd_router(store.output_root.resolve(), jobs, base_config.resolve()))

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
