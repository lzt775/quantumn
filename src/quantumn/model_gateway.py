"""Common chat policy and provider-reported usage across research processes."""
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import lru_cache
import json
import logging
import math
import os
from pathlib import Path
import sqlite3
import time
import tomllib
from uuid import uuid4

import requests
from quantumn.runtime import ROOT

ROLE = ContextVar("quantumn_role", default="")
DEFAULT_CONFIG = ROOT / "configs/models.toml"


@contextmanager
def acting_as(name):
    token = ROLE.set(name)
    try:
        yield
    finally:
        ROLE.reset(token)


def begin_trace(outputs, run_id=None):
    os.environ.setdefault("QUANTUMN_TRACE_DB", str(Path(outputs).resolve() / "telemetry/calls.sqlite3"))
    os.environ.setdefault("QUANTUMN_RUN_ID", run_id or uuid4().hex)
    return os.environ["QUANTUMN_RUN_ID"]


@lru_cache(maxsize=8)
def _read(path, stamp):
    return tomllib.loads(path.read_text(encoding="utf8"))


def config():
    path = Path(os.environ.get("QUANTUMN_MODELS_CONFIG") or DEFAULT_CONFIG)
    return _read(path, path.stat().st_mtime_ns)


def policy(engine, role):
    section = config().get(engine, {})
    options = {k:v for k,v in section.items() if k != "roles"}
    roles = section.get("roles", {})
    for key in (role, *role.split(".")):
        if key in roles:
            options.update(roles[key])
            break
    for key, value in options.items():
        if key in ("timeout","max_tokens","retries"):
            if type(value) is not int or value < (0 if key=="retries" else 1):
                raise ValueError(f"{engine}.{key} 配置无效")
        elif key == "temperature":
            if type(value) not in (int,float) or not 0 <= value <= 2:
                raise ValueError("temperature 应在 0 到 2 之间")
        elif key != "model" or not isinstance(value,str) or not value.strip():
            raise ValueError(f"{engine} 的模型配置项无效：{key}")
    return options


def apply_options(payload, settings):
    return {**payload, **{k:v for k,v in settings.items() if k in ("model","temperature","max_tokens")}}


def log_stage(path, run_id, stage):
    _record(dict(run_id=run_id, stage=stage, at=datetime.now(timezone.utc).isoformat()),path)


def _record(event, path=None):
    path = path or os.getenv("QUANTUMN_TRACE_DB")
    if not path:
        return
    try:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(target,timeout=5)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS calls (run_id TEXT, body TEXT)")
            db.execute("CREATE INDEX IF NOT EXISTS by_run ON calls(run_id)")
            db.execute("INSERT INTO calls VALUES (?, ?)", (event["run_id"], json.dumps(event,ensure_ascii=False)))
    except (OSError,sqlite3.Error):
        logging.getLogger(__name__).warning("模型调用记录写入失败",exc_info=True)


def usage_report(path, run_id):
    calls = []
    if path.is_file():
        with closing(sqlite3.connect(path)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='calls'").fetchone():
                calls = [json.loads(r[0]) for r in db.execute(
                    "SELECT body FROM calls WHERE run_id=? ORDER BY rowid",(run_id,))]
    stages = [entry for entry in calls if "stage" in entry]
    calls = [entry for entry in calls if "call_id" in entry]
    totals = {}
    for k in ("prompt_tokens","completion_tokens","estimated_usd"):
        values = [entry[k] for entry in calls if entry.get(k) is not None]
        totals[k] = sum(values) if values else None
        totals[k+"_missing"] = len(calls)-len(values)
    return dict(run_id=run_id,stages=stages,calls=calls,count=len(calls),totals=totals)


@contextmanager
def measure(engine, role, model):
    start = time.monotonic()
    event = dict(run_id=os.getenv("QUANTUMN_RUN_ID"), call_id=uuid4().hex, engine=engine,
                 role=role, model=model, started_at=datetime.now(timezone.utc).isoformat())
    details = {}
    try:
        yield details
    except Exception as exc:
        event["error"] = type(exc).__name__
        raise
    finally:
        event["duration_ms"] = round((time.monotonic()-start)*1000)
        event.update({k:details[k] for k in ("http","finish_reason","attempt") if k in details})
        usage = details.get("usage") or {}
        for k in ("prompt_tokens","completion_tokens"):
            v = usage.get(k) if isinstance(usage,dict) else getattr(usage,k,None)
            if type(v) is int and v >= 0:
                event[k] = v
        price = config().get("prices",{}).get(model)
        if price and "prompt_tokens" in event and "completion_tokens" in event:
            if all(type(price.get(k)) in (float,int) and math.isfinite(price[k]) and price[k]>=0
                   for k in ("input","output")):
                event["estimated_usd"] = (event["prompt_tokens"]*price["input"] +
                                          event["completion_tokens"]*price["output"])/1e6
        _record(event)


def chat_post(engine, role, endpoint, *, json, **kwargs):
    settings = policy(engine,role)
    payload = apply_options(json,settings)
    retries = settings.get("retries",0)
    if "timeout" in settings:
        kwargs["timeout"] = (10,settings["timeout"])
    for attempt in range(retries+1):
        try:
            with measure(engine,role,payload["model"]) as event:
                event["attempt"] = attempt+1
                response = requests.post(endpoint,json=payload,**kwargs)
                event["http"] = response.status_code
                if response.ok:
                    body = response.json()
                    if isinstance(body,dict):
                        event["usage"] = body.get("usage")
                        choices = body.get("choices")
                        if choices and isinstance(choices[0],dict):
                            event["finish_reason"] = choices[0].get("finish_reason")
                if response.status_code not in (429,502,503,504) or attempt == retries:
                    return response
        except requests.ConnectTimeout:
            if attempt == retries:
                raise
        time.sleep(min(2 ** min(attempt,4), 15))
