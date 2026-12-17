"""Read public experiment summaries and Qlib recorder metadata for one run."""
from datetime import datetime, timezone
import csv
import json
from math import isfinite
import re
from quantumn.web.rd_accounts import account_details


def training_series(recorder):
    series = {}
    for path in (recorder / "metrics").glob("*"):
        if not path.is_file() or not re.search(r"(?:^|[._-])(?:train|valid|validation)(?:$|[._-])", path.name, re.I):
            continue
        points = {}
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    stamp, value, step = line.split()
                    step, value, stamp = int(step), float(value), int(stamp)
                except ValueError:
                    continue
                if isfinite(value) and (step not in points or stamp >= points[step][0]):
                    points[step] = stamp, value
        if points:
            steps = sorted(points)
            if len(steps) > 600:
                steps = [steps[round(i*(len(steps)-1)/599)] for i in range(600)]
            series[path.name] = [[i, points[i][1]] for i in steps]
    return series


def account_series(workspace):
    auction = workspace / "auction_daily.csv"
    def read_values(path, fields):
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = {}
            for row in csv.DictReader(stream):
                try:
                    day = datetime.strptime(row["date"], "%Y-%m-%d").date().isoformat()
                    values = [float(row[key]) for key in fields]
                except (TypeError, ValueError, KeyError):
                    continue
                if all(isfinite(v) for v in values):
                    rows[day] = values
            return rows
    if auction.is_file():
        return read_values(auction, ["baseline", "model", "all_high"])
    for candidate in sorted(workspace.glob("account_*/RD_account.csv")):
        baseline = candidate.with_name("baseline_account.csv")
        if baseline.is_file():
            base, rd = read_values(baseline, ["equity"]), read_values(candidate, ["equity"])
            return {d: base[d]+rd[d] for d in sorted(base.keys() & rd.keys())}
    return {}


def snapshot(folder):
    checks = {p.stem:json.loads(p.read_bytes()) for p in (folder/"formula_checks").glob("*.json")}
    labs = []
    for path in sorted((folder / "workspaces").glob("*/factor_lab.json")):
        report = json.loads(path.read_bytes())
        if report["factors"] or report["models"]:
            labs.append(dict(report, workspace=path.parent.name))
    factors = []
    for path in (folder / "factor_events").glob("*/*.json"):
        try:
            entry = json.loads(path.read_bytes())
            factors.append(dict(entry, round=int(path.parent.name)))
        except (OSError, ValueError):
            continue
    events = []
    for path in sorted((folder / "progress").glob("*.json")):
        try:
            events.append(json.loads(path.read_bytes()))
        except (FileNotFoundError, json.JSONDecodeError):
            continue
    recorders = []
    accounts = {}
    phases = {}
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
            workspace = meta.parents[3]
            recorders.append(dict(id=meta.parent.name, start=timestamp("start_time"), end=timestamp("end_time"),
                                  status=fields.get("status"), params=params, workspace=workspace.name,
                                  training_series=training_series(meta.parent)))
            if workspace.name not in accounts:
                accounts[workspace.name] = account_series(workspace)
                if (workspace / "validation_recorder.json").is_file():
                    phases[workspace.name] = "valid"
        except (OSError, ValueError):
            continue
    frozen = folder / "frozen_evaluation"
    if (frozen / "auction_daily.csv").is_file() or (frozen/"account_final/RD_account.csv").is_file():
        accounts[frozen.name] = account_series(frozen)
        phases[frozen.name] = "frozen"
    return dict(events=sorted(events, key=lambda e: e["at"]), factors=sorted(factors,key=lambda e:e["at"]),
                checks=checks,labs=labs, ledgers=account_details(folder, accounts, phases),
                recorders=sorted(recorders, key=lambda r: r["start"]),
                account_phases=phases,
                accounts={k:v for k,v in accounts.items() if v})
