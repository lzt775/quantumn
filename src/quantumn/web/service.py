"""Read experiment artifacts and queue research runs for the local dashboard."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
from threading import Lock
from typing import Callable
from uuid import uuid4

import numpy as np
import pandas as pd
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
        self.runner = runner
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="quantumn-research")
        self.lock = Lock()
        self.jobs: dict[str, dict] = {}

    def submit(self, request: ExperimentInput) -> dict:
        variants = self.store.validate_request(request)
        job_id = uuid4().hex[:12]
        now = datetime.now(timezone.utc).isoformat()
        job = {
            "id": job_id, "status": "queued", "created_at": now,
            "current": 0, "total": len(variants), "variant": None,
            "comparison_id": None, "error": None,
        }
        with self.lock:
            self.jobs[job_id] = job
        self.executor.submit(self._execute, job_id, request, variants)
        return job.copy()

    def get(self, job_id: str) -> dict:
        with self.lock:
            if job_id not in self.jobs:
                raise KeyError(job_id)
            return self.jobs[job_id].copy()

    def submit_task(self, task: Callable[[], dict]) -> dict:
        job_id = uuid4().hex[:12]
        job = {"id": job_id, "status": "queued", "created_at": datetime.now(timezone.utc).isoformat()}
        with self.lock:
            self.jobs[job_id] = job.copy()

        def execute():
            self._update(job_id, status="running")
            try:
                self._update(job_id, result=task(), status="completed")
            except Exception as exc:
                self._update(job_id, error=str(exc), status="failed")

        self.executor.submit(execute)
        return job

    def _update(self, job_id: str, **changes: object) -> None:
        with self.lock:
            self.jobs[job_id].update(changes)

    def _execute(self, job_id: str, request: ExperimentInput, variants: list[dict]) -> None:
        self._update(job_id, status="running")
        try:
            def progress(current: int, total: int, variant: str) -> None:
                self._update(job_id, current=current, total=total, variant=variant)

            output_dir = self.runner(
                self.store.base_config, f"web_compare_{request.start:%Y%m%d}_{request.end:%Y%m%d}",
                variants,
                shared_overrides=self.store.shared_overrides(request),
                on_progress=progress,
            )
            self._update(job_id, status="completed", current=len(variants),
                         variant=None, comparison_id=output_dir.name)
        except Exception as exc:
            self._update(job_id, status="failed", error=str(exc))
