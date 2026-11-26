"""Reproduce the frozen five-session ETF factor with RD-Agent's single-task factor coder."""
import argparse
import ast
import hashlib
import json
import operator
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter
from datetime import date, datetime, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd
import requests
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from track_etf_forward import ARCHIVE, FIELDS, history
from rebuild_etf_inputs import SNAPSHOT, multiplier, read_snapshot
from quantumn.strategies.etf_forward_v1 import close_location_scores

SCENARIO = """Implement one numeric expression for a single ETF's chronologically sorted daily Series.
Return a JSON object with key code containing ONLY one expression. Allowed names: high, low, close,
amount_cny, nan (missing). Allowed operations: +, -, *, /, >, numeric literals, WHERE(condition, yes, no),
SUM5(series) = trailing sum of five observations, missing unless all five exist.
Each operation is elementwise except SUM5. Do not use imports, assignments, attributes or markdown."""
DESCRIPTION = """Five-session turnover-weighted closing location. For each day with positive range,
closing location is twice the distance of close above low divided by the high-low range, minus one.
A flat day has location zero and keeps its turnover weight. Use each day's own raw price units,
including on split days. Weight by traded amount in CNY. Return missing on insufficient history
or zero total turnover. Use only observations available through the current close."""


class EtfScenario:
    def get_scenario_all_desc(self, task, filtered_tag=None):
        return SCENARIO


class Gateway:
    """Single-call completion backend for the existing ETF gateway, with provider usage capture."""
    chat_token_limit = 32000
    call_limit = 1
    max_tokens = 1000
    calls = []
    settings = {}

    def __init__(self, use_chat_cache=False):
        pass

    def build_messages_and_calculate_token(self, user_prompt, system_prompt):
        # A conservative byte bound suffices for the upstream prompt-length check.
        return len((system_prompt + user_prompt).encode("utf-8"))

    def build_messages_and_create_chat_completion(self, user_prompt, system_prompt, **kwargs):
        if len(self.calls) >= self.call_limit:
            raise RuntimeError("已达到本次实验的模型请求上限")
        settings = self.settings
        body = {"model": settings["ETF_LLM_MODEL"], "max_tokens": self.max_tokens, "messages": [
            {"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]}
        if settings.get("ETF_LLM_THINKING"):
            body["thinking"] = {"type": settings["ETF_LLM_THINKING"]}
        self.calls.append({"status": "submitted"})
        started = perf_counter()
        response = requests.post(settings["ETF_LLM_BASE_URL"].rstrip("/") + "/chat/completions",
                                 headers={"Authorization": "Bearer " + settings["ETF_LLM_API_KEY"]},
                                 json=body, timeout=(10, 150), allow_redirects=False)
        call = self.calls[-1]
        call.update(http=response.status_code, seconds=round(perf_counter() - started, 3))
        if response.status_code != 200:
            raise RuntimeError(f"模型请求失败，HTTP {response.status_code}")
        result = response.json()
        usage = result.get("usage") or {}
        call.update(status="received", model=result.get("model"), usage=usage,
                    provider_cost=result.get("cost", usage.get("cost")),
                    gateway_cost_usd=response.headers.get("x-litellm-response-cost"))
        return result["choices"][0]["message"]["content"]


def generate(upstream, credentials, previous):
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    sys.path.insert(0, str(upstream))
    from rdagent.components.coder.CoSTEER.knowledge_management import CoSTEERQueriedKnowledgeV1
    from rdagent.components.coder.factor_coder import FactorMultiProcessEvolvingStrategy
    from rdagent.components.coder.factor_coder.config import FACTOR_COSTEER_SETTINGS
    from rdagent.components.coder.factor_coder.factor import FactorTask
    from rdagent.oai.llm_conf import LLM_SETTINGS

    values = dotenv_values(credentials, encoding="utf-8-sig", interpolate=False)
    for key in ("ETF_LLM_MODEL", "ETF_LLM_BASE_URL", "ETF_LLM_API_KEY", "ETF_LLM_THINKING"):
        Gateway.settings[key] = os.environ.get(key) or values.get(key)
        if key != "ETF_LLM_THINKING" and not Gateway.settings[key]:
            raise ValueError(f"缺少 {key}")
    LLM_SETTINGS.backend = "__main__.Gateway"
    task = FactorTask("weighted_close_location_5", DESCRIPTION, "Turnover-weighted mean of daily closing location")
    key = task.get_task_information()
    failed = []
    if previous:
        report = json.loads((previous / "run.json").read_text(encoding="utf-8"))
        if report["status"] != "mismatch":
            raise ValueError("纠错输入必须是存在数值差异的实验目录")
        rows = pd.read_csv(previous / "daily_parity.csv")
        bad = rows.loc[~rows.match, ["ticker", "date", "reference", "rdagent", "diagnostic"]]
        feedback = ("These rows failed the comparison. For high==low the ENTIRE daily location must equal 0: "
                    "guard the full normalized location (including its subtraction of 1) with "
                    "WHERE(high > low, <entire location>, 0). A guard on only its denominator, "
                    "fraction or final rolling sum is insufficient. The day's amount remains in the denominator.\n" +
                    bad.head(8).to_string(index=False))
        code = (previous / "expression.txt").read_text(encoding="utf-8")
        failed.append(SimpleNamespace(implementation=SimpleNamespace(all_codes=code), feedback=feedback))
    knowledge = CoSTEERQueriedKnowledgeV1(task_to_former_failed_traces={key: (failed, None)},
                                          task_to_similar_task_successful_knowledge={key: []})
    coder = FactorMultiProcessEvolvingStrategy(scen=EtfScenario(), settings=FACTOR_COSTEER_SETTINGS)
    return coder.implement_one_task(task, knowledge)


def calculate(expression, frame):
    """Interpret the numeric expression. Generated text is never executed as Python."""
    operations = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}

    def visit(node):
        if isinstance(node, ast.Name) and node.id == "nan":
            return np.nan
        if isinstance(node, ast.Name) and node.id in {"high", "low", "close", "amount_cny"}:
            return frame[node.id]
        if isinstance(node, ast.Constant) and type(node.value) in (float, int):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -visit(node.operand)
        if isinstance(node, ast.BinOp) and type(node.op) in operations:
            return operations[type(node.op)](visit(node.left), visit(node.right))
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], ast.Gt):
            return visit(node.left) > visit(node.comparators[0])
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            if node.func.id == "SUM5" and len(node.args) == 1:
                return visit(node.args[0]).rolling(5, min_periods=5).sum()
            if node.func.id == "WHERE" and len(node.args) == 3:
                return pd.Series(np.where(*(visit(arg) for arg in node.args)), index=frame.index)
        raise ValueError("表达式超出本实验的运算范围：" + ast.dump(node))

    value = visit(ast.parse(expression.strip(), mode="eval").body)
    if not isinstance(value, pd.Series) or not value.index.equals(frame.index):
        raise ValueError("需要每个输入日期对应一个因子值")
    return value


def reconcile(expression, dest, as_of):
    original_archive = (ARCHIVE / "intraday/tencent_588170_101.json").is_file()
    frames = history() if original_archive else read_snapshot()
    sessions = (ROOT / "outputs/etf_forward_v1/sessions").glob("????-??-??.json") if original_archive else []
    for path in sorted(sessions):
        if path.stem > as_of:
            continue
        session = json.loads(path.read_text(encoding="utf-8"))
        for code, frame in frames.items():
            frame.loc[session["date"]] = [session["quotes"][code][field] for field in FIELDS]
    if not original_archive and as_of > min(frame.index[-1] for frame in frames.values()):
        raise ValueError("回放截止日晚于重建行情的最后交易日")
    frames = {code: frame.loc[:as_of].copy() for code, frame in frames.items()}
    if any(frame.empty for frame in frames.values()):
        raise ValueError("截止日需要覆盖三只 ETF 上市后的样本")
    audit = (pd.read_csv(ARCHIVE / "allocation_signals/close_signal/price_audit.csv", dtype={"etf": str})
             if original_archive else None)
    sample = pd.DataFrame({"high": [2, 3, 2, 4, 2, 5, 2], "low": [1, 1, 2, 2, 1, 2, 1],
                           "close": [2, 2, 2, 3, 1, 4, 2], "amount_cny": [0, 0, 0, 0, 0, 8, 10]},
                          index=pd.Index(["case-" + str(i) for i in range(1, 8)], name="date"))
    # Flat bar with positive turnover in a mature window tests retention of its weight.
    sample.loc["case-8"] = [3, 3, 3, 11]
    frames["fixture"] = sample
    reference = close_location_scores(frames)
    records = []
    for code, frame in frames.items():
        if not frame.index.is_unique or not frame.index.is_monotonic_increasing:
            raise ValueError(f"{code} 日期重复或未按时间排序")
        ref = reference[code].reindex(frame.index)
        value = calculate(expression, frame)
        table = frame.copy()
        table["ticker"] = code
        table["warmup"] = np.arange(len(frame)) < 4
        table["flat"] = frame.high == frame.low
        multipliers = (audit[audit.etf == code].set_index("date").multiplier if original_archive
                       else multiplier(frame.index, code))
        split = multipliers.diff().fillna(0).ne(0).reindex(frame.index, fill_value=False)
        table["split_day"] = split
        table["split_window"] = split.rolling(5, min_periods=1).max().astype(bool)
        table["zero_weight"] = frame.amount_cny.rolling(5).sum().eq(0)
        table["reference"], table["rdagent"], table["abs_error"] = ref, value, (ref - value).abs()
        table["match"] = np.isclose(ref, value, atol=1e-12, rtol=0, equal_nan=True)
        table["diagnostic"] = np.select(
            [table.match, ref.isna() != value.isna(), table.flat, table.split_window],
            ["", "missing-value disagreement", "flat bar weighting", "split window disagreement"],
            default="numeric disagreement; inspect current and four preceding rows")
        records.append(table)
    rows = pd.concat(records).rename_axis("date").reset_index()
    rows.to_csv(dest / "daily_parity.csv", index=False, encoding="utf-8-sig")
    return {"data_source": str(ARCHIVE if original_archive else SNAPSHOT), "rows_by_ticker": rows.groupby("ticker").size().to_dict(),
            "mismatches": int((~rows.match).sum()), "max_abs_error": rows.abs_error.max(),
            "input_digest": hashlib.sha256(rows[["date", "ticker", *FIELDS]].to_csv(index=False).encode()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, help="本次因子校验的新目录")
    parser.add_argument("--upstream", type=Path, default=ROOT.parent / "RD-Agent")
    parser.add_argument("--credentials", type=Path, default=ROOT.parent / "TradingAgents-CN/.env")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--replay", type=Path, help="使用之前生成的 expression.txt，无需模型")
    mode.add_argument("--retry-from", type=Path, help="将一份失败记录的公式与对账差异反馈给上游生成器")
    parser.add_argument("--as-of", type=date.fromisoformat, help="归档行情截止日；回放默认继承原记录")
    args = parser.parse_args()
    upstream, credentials = args.upstream.resolve(), args.credentials.resolve()
    saved = args.replay.resolve() if args.replay else None
    previous = args.retry_from.resolve() if args.retry_from else None
    original = {}
    if saved and saved.with_name("run.json").is_file():
        original = json.loads(saved.with_name("run.json").read_text(encoding="utf-8"))
    elif previous:
        original = json.loads((previous / "run.json").read_text(encoding="utf-8"))
    as_of = str(args.as_of or original.get("as_of") or datetime.now().date())
    dest = (args.output_dir or ROOT / "outputs/rdagent_etf" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")).resolve()
    dest.mkdir(parents=True)
    if __name__ == "__main__":
        from quantumn.rd_runner import register_runner
        register_runner(dest)
    os.chdir(dest)
    start = perf_counter()
    meta = {"mode": "replay" if saved else "upstream_factor_coder", "status": "incomplete", "calls": Gateway.calls,
            "as_of": as_of, "python": sys.version.split()[0], "pandas": pd.__version__}
    try:
        if saved:
            expression = saved.read_text(encoding="utf-8")
            meta["replayed_from"] = str(saved)
        else:
            meta["upstream_commit"] = subprocess.check_output(["git", "-C", str(upstream), "rev-parse", "HEAD"], text=True).strip()
            if previous:
                meta["retry_from"] = str(previous)
            expression = generate(upstream, credentials, previous)
        (dest / "expression.txt").write_text(expression, encoding="utf-8")
        meta.update(reconcile(expression, dest, as_of))
        if original.get("as_of") == as_of and "input_digest" in original and original["input_digest"] != meta["input_digest"]:
            raise ValueError("回放输入与原记录不一致")
        meta["status"] = "pass" if meta["mismatches"] == 0 else "mismatch"
    finally:
        meta["elapsed_seconds"] = round(perf_counter() - start, 3)
        (dest / "run.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        print(dest)
    if meta["status"] != "pass":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
