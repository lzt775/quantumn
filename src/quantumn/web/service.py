"""Read experiment artifacts and queue research runs for the local dashboard."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
import json
import os
import signal
import subprocess
from pathlib import Path
import re
from threading import Lock
from typing import Callable
from uuid import uuid4

import numpy as np
import pandas as pd
from quantumn.model_gateway import log_stage
from pydantic import BaseModel, Field

from quantumn.config import load_config
from quantumn.factors.factory import available_factors, make_factor
from quantumn.workflows.compare import run_variants


TABLE_FILES = {
    "scores": ("scores.csv", "asof_date"),
    "factor_values": ("factor_values.csv", "asof_date"),
    "targets": ("targets.csv", "decision_date"),
    "trades": ("trades.csv", "trade_date"),
    "holdings": ("holdings.csv", "date"),
    "daily": ("daily.csv", "datetime"),
    "data_health": ("data_health.csv", "date"),
}
SAFE_ID = re.compile(r"[A-Za-z0-9_]+\Z")


class VariantInput(BaseModel):
    factor: str
    window: int = Field(ge=2, le=252)


class ExperimentInput(BaseModel):
    start: date
    end: date
    evaluation_start: date
    variants: list[VariantInput] = Field(min_length=2, max_length=8)


class ArtifactStore:
    def __init__(self, base_config: Path):
        self.base_config = base_config.resolve()
        self.config = load_config(self.base_config)
        self.output_root = self.config.output_dir

    def data_range(self) -> tuple[str, str]:
        calendar = self.config.data_dir / "calendars" / "day.txt"
        with calendar.open(encoding="utf-8") as handle:
            first = handle.readline().strip()
            last = first
            for line in handle:
                if line.strip():
                    last = line.strip()
        instruments = self.config.data_dir / "instruments" / f"{self.config.universe}.txt"
        with instruments.open(encoding="utf-8") as handle:
            first_membership = min(line.split()[1] for line in handle if line.strip())
        return max(first, first_membership), last

    def meta(self) -> dict:
        first, last = self.data_range()
        return {
            "factors": available_factors(),
            "data_min": first,
            "data_max": last,
            "defaults": {
                "start": self.config.start.isoformat(),
                "end": self.config.end.isoformat(),
                "evaluation_start": self.config.evaluation_start.isoformat(),
                "variants": [
                    {"factor": "momentum", "window": 20},
                    {"factor": "momentum", "window": 60},
                    {"factor": "low_volatility", "window": 20},
                ],
            },
            "shared_settings": {
                "universe": self.config.universe,
                "benchmark": self.config.benchmark,
                "top_n": self.config.top_n,
                "invested_fraction": self.config.invested_fraction,
                "rebalance": self.config.rebalance,
                "deal_price": self.config.deal_price,
                "data_release": self.config.data_release,
            },
        }

    def validate_request(self, request: ExperimentInput) -> list[dict]:
        first, last = self.data_range()
        if not first <= request.start.isoformat() < request.evaluation_start.isoformat() <= request.end.isoformat() <= last:
            raise ValueError(f"日期需满足 {first} ≤ 起始日 < 分段日 ≤ 结束日 ≤ {last}")
        variants = []
        seen = set()
        for item in request.variants:
            make_factor(item.factor, item.window)
            name = f"{item.factor}_{item.window}"
            if name in seen:
                raise ValueError(f"重复方案：{name}")
            seen.add(name)
            variants.append({"name": name, "factor": item.factor, "lookback_days": item.window})
        # Validate the exact merged configuration before adding a background job.
        shared = self.shared_overrides(request)
        for variant in variants:
            load_config(self.base_config, {**shared, **variant})
        return variants

    @staticmethod
    def shared_overrides(request: ExperimentInput) -> dict[str, str]:
        return {
            "start": request.start.isoformat(),
            "end": request.end.isoformat(),
            "evaluation_start": request.evaluation_start.isoformat(),
        }

    def _directory(self, identifier: str, marker: str) -> Path:
        if not SAFE_ID.fullmatch(identifier):
            raise FileNotFoundError(identifier)
        path = (self.output_root / identifier).resolve()
        if path.parent != self.output_root.resolve() or not (path / marker).is_file():
            raise FileNotFoundError(identifier)
        return path

    def comparison_directory(self, identifier: str) -> Path:
        return self._directory(identifier, "comparison.json")

    def run_directory(self, identifier: str) -> Path:
        return self._directory(identifier, "summary.json")

    def list_comparisons(self) -> list[dict]:
        if not self.output_root.is_dir():
            return []
        items = []
        for path in self.output_root.iterdir():
            manifest_path = path / "comparison.json"
            if not path.is_dir() or not manifest_path.is_file():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                variants = manifest["variants"]
                config = variants[0]["config"]
                items.append({
                    "id": path.name,
                    "created_at": manifest.get("run_at_utc", ""),
                    "start": config["start"],
                    "end": config["end"],
                    "evaluation_start": config["evaluation_start"],
                    "variants": [item["name"] for item in variants],
                })
            except (OSError, KeyError, ValueError, TypeError):
                continue
        return sorted(items, key=lambda item: item["id"], reverse=True)

    def comparison(self, identifier: str) -> dict:
        directory = self.comparison_directory(identifier)
        manifest = json.loads((directory / "comparison.json").read_text(encoding="utf-8"))
        table = json.loads(pd.read_csv(directory / "comparison.csv").to_json(orient="records"))
        runs = []
        for item in manifest["variants"]:
            run_id = Path(item["output_dir"]).name
            runs.append(self.run(run_id))
        return {"id": identifier, "manifest": manifest, "table": table, "runs": runs}

    def run(self, identifier: str) -> dict:
        directory = self.run_directory(identifier)
        summary = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
        daily = pd.read_csv(directory / "daily.csv", usecols=["datetime", "bench", "net_equity_index"])
        benchmark = (1 + daily["bench"].fillna(0)).cumprod()
        net = daily["net_equity_index"]
        peak = np.maximum.accumulate(np.r_[1.0, net.to_numpy()])[1:]
        series = [
            {
                "date": str(day),
                "equity": float(equity),
                "benchmark": float(bench),
                "drawdown": float(equity / high - 1),
            }
            for day, equity, bench, high in zip(daily["datetime"], net, benchmark, peak)
        ]
        return {
            "id": identifier, "summary": summary, "series": series,
            "tables": [kind for kind, (filename, _) in TABLE_FILES.items() if (directory / filename).is_file()],
        }

    def table(self, identifier: str, kind: str, *, limit: int, offset: int, day: str | None = None) -> dict:
        if kind not in TABLE_FILES:
            raise ValueError(f"unknown table: {kind}")
        directory = self.run_directory(identifier)
        filename, date_column = TABLE_FILES[kind]
        frame = pd.read_csv(directory / filename, encoding="utf-8-sig")
        if day:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                raise ValueError("date must be YYYY-MM-DD")
            frame = frame.loc[frame[date_column].astype(str).str[:10] == day]
        if kind == "scores":
            frame = frame.sort_values(["asof_date", "score"], ascending=[False, False], kind="stable")
        else:
            frame = frame.sort_values(date_column, ascending=False, kind="stable")
        total = len(frame)
        page = frame.iloc[offset:offset + limit]
        return {
            "columns": list(frame.columns),
            "rows": json.loads(page.to_json(orient="records")),
            "total": total,
            "offset": offset,
            "limit": limit,
        }

    def download(self, identifier: str, kind: str) -> Path:
        if kind not in TABLE_FILES:
            raise ValueError(f"unknown table: {kind}")
        path = self.run_directory(identifier) / TABLE_FILES[kind][0]
        if not path.is_file():
            raise FileNotFoundError(path)
        return path


class JobManager:
    def __init__(self, store: ArtifactStore, runner: Callable = run_variants):
        self.store = store
        self.trace_db = store.output_root.resolve() / "telemetry/calls.sqlite3"
        self.runner = runner
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="quantumn-research")
        self.lock = Lock()
        self.jobs: dict[str, dict] = {}

        self.processes = {}
        self.on_cancel = {}

    def submit(self, request: ExperimentInput) -> dict:
        variants = self.store.validate_request(request)

        def compare(job_id):
            def progress(current, total, variant):
                with self.lock:
                    if self.jobs[job_id]["status"] == "stopping":
                        raise InterruptedError("比较实验已停止")
                    self.jobs[job_id].update(current=current, total=total, variant=variant)

            def before_publish():
                with self.lock:
                    if self.jobs[job_id]["status"] == "stopping":
                        raise InterruptedError("比较实验已停止")
                    self.jobs[job_id]["publishing"] = True

            output = self.runner(
                self.store.base_config, f"web_compare_{request.start:%Y%m%d}_{request.end:%Y%m%d}",
                variants, shared_overrides=self.store.shared_overrides(request), on_progress=progress, before_publish=before_publish,
            )
            return {"comparison_id": output.name}

        return self._queue(compare, current=0, total=len(variants), variant=None, comparison_id=None, error=None)

    def get(self, job_id: str) -> dict:
        with self.lock:
            return self.jobs[job_id].copy()

    def submit_task(self, task, *, on_cancel=None, **fields):
        return self._queue(lambda job_id: {"result": task(job_id)}, on_cancel=on_cancel, **fields)

    def active_rd_jobs(self):
        with self.lock:
            return { (job["mode"], job["run_id"]): job.copy() for job in self.jobs.values()
                     if "run_id" in job and job["status"] in ("queued", "running", "stopping") }

    def running_pid(self, job_id):
        with self.lock:
            worker = self.processes.get(job_id)
            if self.jobs[job_id]["status"] == "running" and worker and worker.poll() is None:
                return worker.pid

    def _queue(self, task, on_cancel=None, **fields):
        job_id = uuid4().hex[:12]
        log_stage(self.trace_db, job_id, "queued")
        job = dict(id=job_id, status="queued", created_at=datetime.now(timezone.utc).isoformat(), **fields)
        with self.lock:
            self.jobs[job_id] = job.copy()
            if on_cancel:
                self.on_cancel[job_id] = on_cancel

        def execute():
            with self.lock:
                if self.jobs[job_id]["status"] == "cancelled":
                    return
                self.jobs[job_id].update(status="running", started_at=datetime.now(timezone.utc).isoformat())
            log_stage(self.trace_db, job_id, "running")
            try:
                result = dict(status="completed", **task(job_id))
            except Exception as exc:
                result = dict(status="failed", error=str(exc))
            with self.lock:
                if self.jobs[job_id]["status"] == "stopping":
                    result = self._cancelled(job_id)
                self.jobs[job_id].update(**result, finished_at=datetime.now(timezone.utc).isoformat())
                self.on_cancel.pop(job_id, None)
                self.processes.pop(job_id, None)
            log_stage(self.trace_db, job_id, result["status"])

        self.executor.submit(execute)
        return job

    def run_process(self, job_id, cmd, **options):
        options["env"] = dict(options.get("env") or os.environ, QUANTUMN_RUN_ID=job_id,
                              QUANTUMN_TRACE_DB=str(self.trace_db))
        with self.lock:
            if self.jobs[job_id]["status"] == "stopping":
                raise InterruptedError("任务已停止")
            process = subprocess.Popen(cmd, start_new_session=os.name != "nt", **options)
            self.processes[job_id] = process
        stdout, stderr = process.communicate()
        return subprocess.CompletedProcess(cmd, process.returncode, stdout, stderr)

    def _cancelled(self, job_id):
        callback = self.on_cancel.pop(job_id, None)
        if callback:
            try:
                callback()
            except OSError as exc:
                return dict(status="cancelled", error=f"任务已停止，历史状态保存失败：{exc}")
        return dict(status="cancelled")

    def cancel(self, job_id):
        with self.lock:
            job = self.jobs[job_id]
            if job["status"] == "queued":
                job.update(**self._cancelled(job_id), finished_at=datetime.now(timezone.utc).isoformat())
                log_stage(self.trace_db, job_id, "cancelled")
            elif job["status"] == "running":
                process = self.processes.get(job_id)
                if process is not None:
                    if process.poll() is not None:
                        return job.copy()
                    if os.name == "nt":
                        killed = subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                                capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
                        if killed.returncode and process.poll() is None:
                            raise RuntimeError("无法停止研究进程树，请重试")
                    else:
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                elif job.get("publishing"):
                    return job.copy()
                job["status"] = "stopping"
            return job.copy()
