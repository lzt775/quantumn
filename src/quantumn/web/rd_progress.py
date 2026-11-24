"""Read public experiment summaries and Qlib recorder metadata for one run."""
from datetime import datetime, timezone
import json
import re


def snapshot(folder):
    events = []
    for path in sorted((folder / "progress").glob("*.json")):
        try:
            events.append(json.loads(path.read_bytes()))
        except (FileNotFoundError, json.JSONDecodeError):
            continue
    recorders = []
    for meta in (folder / "workspaces").glob("*/mlruns/*/*/meta.yaml"):
        try:
            fields = dict(re.findall(r"^(start_time|end_time|status): (\d+)$", meta.read_text(), re.M))
            if "start_time" not in fields:
                continue
            params = {}
            for key in ("model.class", "model.kwargs.method", "model.kwargs.validation",
                        "dataset.kwargs.handler.kwargs.instruments", "model.kwargs.n_epochs"):
                path = meta.parent / "params" / key
                if path.is_file():
                    params[key] = path.read_text(encoding="utf-8")[:200]
            def timestamp(key):
                return datetime.fromtimestamp(int(fields[key]) / 1000, timezone.utc).isoformat() if key in fields else None
            recorders.append(dict(id=meta.parent.name, start=timestamp("start_time"), end=timestamp("end_time"),
                                  status=fields.get("status"), params=params))
        except (OSError, ValueError):
            continue
    return dict(events=sorted(events, key=lambda e: e["at"]), recorders=sorted(recorders, key=lambda r: r["start"]))
