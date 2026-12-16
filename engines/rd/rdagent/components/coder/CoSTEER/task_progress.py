"""Per-factor events are written by the worker that runs the actual task."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from rdagent.core.utils import multiprocessing_wrapper


def report(task, phase, status="started", **fields):
    directory = os.getenv("QUANTUMN_FACTOR_EVENTS")
    if not directory or not hasattr(task, "factor_name"):
        return
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    event = dict(name=task.factor_name, phase=phase, status=status, pid=os.getpid(),
                 at=datetime.now(timezone.utc).isoformat(), **fields)
    path = root / (uuid4().hex + ".tmp")
    path.write_text(json.dumps(event, ensure_ascii=False), encoding="utf-8")
    path.replace(path.with_suffix(".json"))


def run_task(fn, args, phase):
    task = args[0]
    report(task, phase)
    try:
        value = fn(*args)
    except Exception as exc:
        report(task, phase, "error", error=type(exc).__name__)
        raise
    if phase == "implement":
        report(task, phase, "done" if value else "empty", code=value if isinstance(value, str) else "")
    else:
        decision = getattr(value, "final_decision", None)
        report(task, phase, "done" if decision is True else "rejected" if decision is False else "skipped",
               feedback=str(getattr(value, "final_feedback", "") or ""))
    return value


def factor_batch(calls, n, *, phase):
    if not calls or not os.getenv("QUANTUMN_FACTOR_EVENTS") or not all(
            hasattr(args[0], "factor_name") for _, args in calls):
        return multiprocessing_wrapper(calls, n=n)
    workers = int(os.getenv("QUANTUMN_FACTOR_WORKERS", str(n)))
    return multiprocessing_wrapper([(run_task, (fn, args, phase)) for fn, args in calls], n=workers)
