"""Bind a dashboard experiment directory to its local launcher process."""
import json
from pathlib import Path

import psutil


def register_runner(directory):
    proc = psutil.Process()
    identity = dict(pid=proc.pid, started=proc.create_time(), cwd=str(Path.cwd()))
    (directory / "runner.json").write_text(json.dumps(identity), encoding="utf-8")
