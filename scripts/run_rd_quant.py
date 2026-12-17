"""Run the upstream fin_quant loop and export its trace for the local dashboard."""
import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import re
import shutil
import tomllib

from dotenv import load_dotenv


class ResumeError(ValueError):
    """A checkpoint or dataset mismatch that can be shown in the dashboard."""


def compatible_frozen_tools(archived, current):
    """Frozen rechecks can read older receipts using newly added optional selectors."""
    if __package__:
        from .rd_proposal_tools import bar_parameters
    else:
        from rd_proposal_tools import bar_parameters
    def strip_docs(value):
        if isinstance(value, dict):
            return {k: strip_docs(v) for k, v in value.items() if k != "description"}
        if isinstance(value, list):
            return [strip_docs(v) for v in value]
        return value
    old, new = strip_docs(archived), strip_docs(current)
    if "read_evidence" not in old:
        new.pop("read_evidence", None)
    if old.keys() != new.keys():
        return False
    legacy_bars = ("fields: array of available field names, start/end: optional ISO dates. "
                   "Returns daily values for up to 40 trailing sessions of the requested window.")
    if old.get("training_bars", {}).get("arguments") == legacy_bars:
        old["training_bars"]["arguments"] = bar_parameters(old["training_bars"]["fields"])
    if old.get("auction_outcomes", {}).get("arguments") == (
        "Optional start/end ISO dates. Observed historical execution and close prices for training comparisons only; never use as predictors."
    ):
        schema = bar_parameters(old["auction_outcomes"]["fields"])
        schema.pop("required")
        old["auction_outcomes"]["arguments"] = schema
    additions = {"training_bars": ("full_window",), "get_market_breadth": ("lookback_days",),
                 "auction_outcomes": ("full_window",),
                 "read_evidence": ("series", "fields", "start", "end", "high_open_only", "row_offset")}
    for name, fields in additions.items():
        if name not in old:
            continue
        old_schema, new_schema = old[name].get("arguments"), new[name].get("arguments")
        if not isinstance(old_schema, dict) or not isinstance(new_schema, dict):
            continue
        for field in fields:
            if field not in old_schema.get("properties", {}) and field not in new_schema.get("required", []):
                new_schema.get("properties", {}).pop(field, None)
    return old == new


def research_signature(folder, brief, options, versions):
    digest = hashlib.sha256(json.dumps([brief, options, versions], ensure_ascii=False,
                                       sort_keys=True).encode("utf8"))
    for name in ("etf_protocol.json", "gap_sessions.json", "provider"):
        path = folder / name
        for file in sorted(path.rglob("*")) if path.is_dir() else [path]:
            if file.is_file():
                digest.update(file.relative_to(folder).as_posix().encode("utf8") + b"\0")
                digest.update(hashlib.sha256(file.read_bytes()).digest())
    return digest.hexdigest()


def proposal_window(*settings):
    start = max(date.fromisoformat(s.train_start) for s in settings)
    end = min(date.fromisoformat(s.train_end) for s in settings)
    holdout = min(date.fromisoformat(boundary) for s in settings for boundary in (s.valid_start, s.test_start))
    end = min(end, holdout - timedelta(days=1))
    if start > end:
        raise ValueError("官方研究场景、因子及模型配置缺少共同训练期")
    return [start.isoformat(), end.isoformat()]


def source_version(repo, paths):
    """Identify the checkout used at launch, including local source edits."""
    try:
        revision = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"],
                                           stderr=subprocess.DEVNULL, text=True, timeout=4).strip()
        changes = subprocess.check_output(["git", "-C", str(repo), "status", "--porcelain", "--", *paths],
                                          stderr=subprocess.DEVNULL, timeout=4)
        version = dict(commit=revision, local_changes=bool(changes.strip()))
        if changes.strip():
            digest = hashlib.sha256(subprocess.check_output(["git", "-C", str(repo), "diff", "--binary", "HEAD", "--", *paths]))
            untracked = subprocess.check_output(["git", "-C", str(repo), "ls-files", "--others", "--exclude-standard",
                                                 "-z", "--", *paths])
            for name in sorted(filter(None, untracked.split(b"\0"))):
                digest.update(name + b"\0" + hashlib.sha256((repo / os.fsdecode(name)).read_bytes()).digest())
            version["changes_sha256"] = digest.hexdigest()
        return version
    except (OSError, subprocess.SubprocessError):
        return None


def run(destination, rounds, question, config, strategy_mode="joint", trading_python=None, reports_db=None,
        ticker=None, market="csi300", symbols=None, training_options=None, resume_from=None, use_history=False, checkpoint_round=None,
        opening_gap=False, research_from=None, recheck_trading_from=None, planner="native", resume_stage=None, design_from=None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from quantumn.rd_options import ResearchOptions
    from quantumn.rd_history import (RUN_ID, checkpoint, checkpoint_memory, matching_history,
                                     remember_round, memory_prompt, MEMORY_RULE)
    previous = {}
    if design_from:
        if research_from or recheck_trading_from or resume_from or use_history:
            raise ResumeError("设计阶段只接受一个来源")
        research_from=design_from
    from quantumn.rd_resume import partial_checkpoint, carry_stage, isolate_workspaces, manager_checkpoint,design_checkpoint
    from quantumn.rd_archive import summary, export_round
    if resume_stage and (not resume_from or checkpoint_round is None):
        raise ResumeError("阶段恢复需要来源实验和轮次")
    if resume_stage and rounds != 1:
        raise ResumeError("阶段恢复只补完当前轮")
    batch_source = None
    recheck = None
    if recheck_trading_from:
        if resume_from or research_from or use_history or not RUN_ID.fullmatch(recheck_trading_from):
            raise ResumeError("经理定点复核需单独指定原实验编号")
        source = destination.resolve().parent / recheck_trading_from
        recheck = json.loads((source / "run.json").read_bytes())
        if not manager_checkpoint(recheck):
            raise ResumeError("来源实验没有可与新增证据一起复核的经理初稿")
        ticker, question = recheck["ticker"], recheck["question"]
        training_options, rounds = recheck["training_requested"], recheck["rounds"]
        opening_gap = True
    if research_from:
        if resume_from or use_history or not RUN_ID.fullmatch(research_from):
            raise ResumeError("查数批次恢复需要单独指定来源实验")
        source = destination.resolve().parent / research_from
        batch_source = json.loads((source / "run.json").read_bytes())
        saved_rounds = batch_source.get("research_rounds", [])
        if (batch_source.get("protocol_type") != "opening_gap" or len(saved_rounds) != 1
                or not saved_rounds[0].get("research_signature") or bool(saved_rounds[0].get("rd_search", {}).get("stop")) != bool(design_from)
                or not saved_rounds[0].get("rd_queries") or checkpoint(source)):
            raise ResumeError("来源实验没有可恢复的首轮竞价查数批次")
        if design_from and not design_checkpoint(source,batch_source):
            raise ResumeError("仅可从查数完成、假设未完成的首轮竞价实验恢复")
        ticker, question = batch_source["ticker"], batch_source["question"]
        training_options, rounds = batch_source["training_requested"], batch_source["rounds"]
        opening_gap = True
    if resume_from:
        if not RUN_ID.fullmatch(resume_from) or use_history:
            raise ValueError("续跑需要有效的来源实验，且沿用原有研究上下文")
        parent = destination.resolve().parent / resume_from
        saved = (parent / "trace/__session__" / str(checkpoint_round-1) / (resume_stage or "4_record")
                 if checkpoint_round is not None else checkpoint(parent))
        if saved is None or not saved.is_file():
            raise ValueError("来源实验没有完整一轮的检查点")
        previous = json.loads((parent / "run.json").read_bytes())
        if resume_stage and saved != partial_checkpoint(parent,previous):
            raise ResumeError("来源阶段不匹配或已变化")
        ticker, question = previous.get("ticker"), previous.get("question","")
        market = previous.get("market", ticker or "csi300")
        symbols = market.split(", ") if re.fullmatch(r"[A-Z]{2}\d{6}(?:, [A-Z]{2}\d{6})*", market) else None
        training_options = previous.get("training_requested", {})
        opening_gap = previous.get("protocol_type") == "opening_gap"
        if opening_gap and json.loads((parent/"etf_protocol.json").read_bytes()).get("evaluation_version") != 2:
            raise ResumeError("来源竞价轮次已把后段结果用于历史评审。验证段独立的新实验请从新一轮开始。")
    if strategy_mode != "joint":
        raise ValueError("新研究和续跑均由 Trading 先分析，请使用 joint")
    if opening_gap and ticker != "588170":
        raise ValueError("开盘研究使用 588170 联合因子研究入口")
    if resume_from or research_from or recheck_trading_from:
        planner = (batch_source or recheck or previous).get("planner","native")
    if planner not in ("native","deepagents"):
        raise ValueError("未知研究规划器")
    options = ResearchOptions.model_validate(training_options or {})
    options.check_scope("fin_quant", ticker)
    if opening_gap:
        unsupported = options.model_dump(exclude_defaults=True).keys() - {"direction", "trainer", "tuning", "compare","sizing","study"}
        if options.direction != "factor" or unsupported:
            raise ValueError("竞价实验固定使用因子分支和已登记的日内评估口径，训练器和超参数可选")
    config = config.resolve()
    reports_db = (reports_db or Path(__file__).resolve().parents[1] / "outputs/etf_research/reports.sqlite3").resolve()
    default_partner = Path(sys.executable)
    trading_python = Path(trading_python or os.getenv("ETF_RESEARCH_PYTHON") or default_partner).resolve()
    destination = destination.resolve()
    from quantumn.model_gateway import begin_trace, acting_as, log_stage
    trace_id = begin_trace(reports_db.parent.parent, destination.name)
    destination.mkdir(parents=True, exist_ok=False)
    if __name__ == "__main__":
        from quantumn.rd_runner import register_runner
        register_runner(destination)
    upstream = Path(os.environ.get("RD_AGENT_ROOT", Path(__file__).resolve().parents[1] / "engines/rd")).resolve()
    workers = dict(analysts=int(os.getenv("QUANTUMN_ANALYST_WORKERS", "1")),
                   factors=int(os.getenv("QUANTUMN_FACTOR_WORKERS", "1")))
    if not (1 <= workers["analysts"] <= 7 and 1 <= workers["factors"] <= 8):
        raise ValueError("分析师并发范围 1–7，因子并发范围 1–8")
    meta = {"status": "running", "trace_id": trace_id, "rounds": rounds, "question": question, "strategy_mode": strategy_mode, "experiments": [],
            "ticker": ticker, "market": ticker or (", ".join(symbols) if symbols else market),
            "training_requested": options.model_dump(), "planner":planner, "workers":workers}

    def save():
        tmp = destination / "run.tmp"
        tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(destination / "run.json")

    if opening_gap:
        meta["protocol_type"] = "opening_gap"
    save()
    try:
        if resume_from:
            inherited = int(saved.parent.name) + (0 if resume_stage else 1)
            meta.update(resume_from=resume_from, inherited_rounds=inherited, rounds=inherited + rounds)
            if "training_reason" in previous:
                meta["training_reason"] = previous["training_reason"]
        if not (upstream / "rdagent/app/qlib_rd_loop/quant.py").is_file():
            raise FileNotFoundError("RD_AGENT_ROOT 未指向包含 fin_quant 的仓库")
        os.chdir(upstream)
        sys.path.insert(0, str(upstream))
        load_dotenv(Path(__file__).resolve().parents[1] / ".env", encoding="utf-8-sig", interpolate=False)
        os.environ["QLIB_QUANT_ACTION_SELECTION"] = options.direction
        training_question = question
        if opening_gap:
            # Keep disclosed holdout counts in the original run request, outside research prompts.
            training_question = re.sub(r"(?:既有)?\s*\d+\s*个评估段高开日", "评估段的高开日", question)
        os.environ["RD_ACTION_QUESTION"] = (training_question + "\n" + options.model_brief).strip()
        os.environ.pop("RD_FACTOR_TRAINING", None)
        os.environ["RD_STUDY"]="1" if options.study else "0"
        os.environ.pop("RD_QLIB_SYMBOLS", None)
        fork = Path(os.getenv("TRADINGAGENTS_CN_ROOT", Path(__file__).resolve().parents[1] / "engines/trading"))
        meta["source_versions"] = {
            "qutumn": source_version(config.parent.parent, ["src", "scripts", "configs"]),
            "RD-Agent": source_version(upstream, ["rdagent"]),
        }
        if strategy_mode == "joint":
            meta["source_versions"]["TradingAgents-CN"] = source_version(fork, ["cli", "core", "tradingagents"])
        from quantumn.runtime import model_settings
        partner = model_settings()
        # Use a complete endpoint/key pair from one provider; never mix credentials.
        if not any(os.environ.get(k) for k in ("OPENAI_API_BASE", "OPENAI_API_KEY", "CHAT_MODEL")):
            model, base, key = (os.getenv(k) or partner.get(k) for k in
                                ("ETF_LLM_MODEL", "ETF_LLM_BASE_URL", "ETF_LLM_API_KEY"))
            if model and base and key:
                os.environ.update(CHAT_MODEL="openai/" + model.removeprefix("openai/"), OPENAI_API_BASE=base, OPENAI_API_KEY=key)
                os.environ.setdefault("EMBEDDING_MODEL", "local/char-hash-2048")
        meta["embedding_model"] = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
        os.environ.update(LOG_TRACE_PATH=str(destination / "trace"), WORKSPACE_PATH=str(destination / "workspaces"))
        if meta["embedding_model"] == "local/char-hash-2048":
            os.environ.setdefault("PROMPT_CACHE_PATH", str(destination / "local_cache.db"))
        os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
        project = config.parent.parent
        if ticker:
            execution_rule = (f"Predict {options.horizon}-session returns from the next open. At each daily decision, "
                              f"if prediction < {options.threshold_bp:g} bp, retain {options.retain_pct:g}% of the tactical sleeve.")
            os.environ.update(RD_ETF_OPTIONS=options.model_dump_json(), RD_LABEL_HORIZON=str(options.horizon),
                              RD_ETF_EXECUTION_RULE=execution_rule)
            worker = Path(__file__).resolve().with_name("rd_etf_native.py")
            if opening_gap:
                worker = worker.with_name("rd_gap_native.py")
                execution_rule = ("At the opening auction observe today's opening gap and completed prior daily bars. "
                                  "Predict today's 09:35 execution-to-close return. On positive gaps with negative prediction "
                                  "sell at most 2% of portfolio equity after 09:35, preserving the 10% core.")
                os.environ.update(RD_ETF_EXECUTION_RULE=execution_rule, RD_OPENING_GAP="1")
            else:
                os.environ.pop("RD_OPENING_GAP", None)
            exe = os.getenv("RD_QLIB_PYTHON") or sys.executable
            meta["stage"] = "准备 ETF 专用行情及机动仓评估区间"
            save()
            if recheck or batch_source:
                for name in ("provider", "full", "debug"):
                    shutil.copytree(source / name, destination / name)
                for name in ("etf_protocol.json", "gap_sessions.json", "holdout_features.h5"):
                    shutil.copyfile(source / name, destination / name)
                if recheck:
                    meta["trading_recheck_from"] = recheck_trading_from
            elif resume_from:
                for name in ("provider","full","debug"):
                    shutil.copytree(parent / name, destination / name)
                shutil.copyfile(parent / "etf_protocol.json", destination / "etf_protocol.json")
                if (parent / "holdout_features.h5").is_file():
                    shutil.copyfile(parent / "holdout_features.h5", destination / "holdout_features.h5")
                if opening_gap:
                    shutil.copyfile(parent / "gap_sessions.json", destination / "gap_sessions.json")
            else:
                subprocess.run([exe, str(worker), str(destination), ticker], check=True)
            protocol = destination / "etf_protocol.json"
            inputs = json.loads(protocol.read_bytes())
            periods = inputs["periods"]
            if inputs.get("evaluation_version") == 2:
                meta["review_period"] = "valid"
            meta["extra_features"] = inputs.get("extra_features", {})
            meta["feature_coverage"] = inputs.get("feature_coverage", {})
            if "validation_end" in inputs:
                meta["validation_end"] = inputs["validation_end"]
            if "coverage" in inputs:
                meta["period_coverage"] = inputs["coverage"]
            os.environ.update(RD_QLIB_PROVIDER=str(destination / "provider"), RD_QLIB_MARKET="all", RD_QLIB_PYTHON=exe,
                              RD_ETF_PROTOCOL=str(protocol), RD_ETF_ACCOUNT_WORKER=str(worker),
                              FACTOR_COSTEER_DATA_FOLDER=str(destination / "full"), FACTOR_COSTEER_DATA_FOLDER_DEBUG=str(destination / "debug"),
                              PICKLE_CACHE_FOLDER_PATH_STR=str(destination / "runner_cache"), MLFLOW_ALLOW_FILE_STORE="true",
                              LOG_LLM_CHAT_CONTENT="false")
            for component in ("QUANT", "FACTOR", "MODEL"):
                for phase, bounds in periods.items():
                    for side, bound in zip(("START","END"), bounds):
                        os.environ[f"QLIB_{component}_{phase.upper()}_{side}"] = bound
        else:
            provider = project / tomllib.loads(config.read_text(encoding="utf-8"))["paths"]["data_dir"]
            if symbols:
                available = {line.split()[0].upper() for line in (provider / "instruments/all.txt").read_text().splitlines() if line.strip()}
                missing = set(symbols) - available
                if missing:
                    raise ValueError("本地 Qlib 缺少标的 " + "、".join(sorted(missing)))
                os.environ["RD_QLIB_SYMBOLS"] = json.dumps(symbols)
            elif not re.fullmatch(r"[a-zA-Z0-9_-]+", market) or not (provider / "instruments" / (market + ".txt")).is_file():
                raise ValueError("所选研究池未包含在本地 Qlib 行情版本中")
            os.environ["RD_QLIB_MARKET"] = market
            os.environ["RD_QLIB_PROVIDER"] = str(provider)
        if os.name == "nt" and not ticker:
            from rd_windows import prepare
            # The upstream runner's cache key omits dates, input release and baseline configuration.
            os.environ["PICKLE_CACHE_FOLDER_PATH_STR"] = str(destination / "runner_cache")
            meta["stage"] = "准备本地 Qlib 数据"
            save()
            meta["data_inputs"] = prepare(upstream, config, destination / "qlib_prepare.log")
            if resume_from and previous.get("data_inputs") != meta["data_inputs"]:
                raise ResumeError("股票池行情缓存版本已变化，请使用带历史经验的新研究")
        if resume_from:
            for component in ("QUANT","FACTOR","MODEL"):
                for phase, bounds in previous["periods"].items():
                    for side, bound in zip(("START","END"), bounds):
                        os.environ[f"QLIB_{component}_{phase.upper()}_{side}"] = bound
        meta["stage"] = "初始化官方研究循环"
        save()
        from rdagent.app.qlib_rd_loop.quant import QUANT_PROP_SETTING, QuantRDLoop

        meta["periods"] = {segment: [getattr(QUANT_PROP_SETTING, segment + "_start"),
                                     getattr(QUANT_PROP_SETTING, segment + "_end")]
                           for segment in ("train", "valid", "test")}
        instruction = training_question
        if options.study:
            from quantumn.rd_check import OPERATORS
            instruction += ("\n提出 2 到 3 个互补且可逐日核对的因子。仅从训练期内部时序折选特征和参数，验证期只比较效果。"
                            "假设阶段遵守当前输出格式，所有值均为字符串，把各因子的计算写入 hypothesis 正文，"
                            "不要产生 factors 数组、嵌套对象或额外字段。下一阶段再单独登记公式。\n"+OPERATORS)
        if not ticker and (symbols or market != "csi300"):
            instruction += f"\nThe configured Qlib investment universe is {meta['market']}."
        if ticker:
            instruction += (f"\nOnly study SH{ticker} as a single ETF time series. Use backward-looking daily features. "
                            + execution_rule + " "
                            "The host scores net gains against the original three-ETF portfolio. IC is temporal. "
                            "Results are retrospective research; no cross-sectional stock selection.")
        from rdagent.app.qlib_rd_loop.conf import FACTOR_PROP_SETTING, MODEL_PROP_SETTING
        from rdagent.oai.llm_utils import APIBackend
        if __package__:
            from .rd_etf_tools import ETFResearchAccess
            from .rd_trading_team import trading_team, team_context, evidence_digest, record_team_event
            from .rd_proposal_tools import choose_rd_queries, collect_evidence, hypothesis_handoff, query_tools, tool_catalog
            from .rd_trading_evidence import end_of_day
        else:
            from rd_etf_tools import ETFResearchAccess
            from rd_trading_team import trading_team, team_context, evidence_digest, record_team_event
            from rd_proposal_tools import choose_rd_queries, collect_evidence, hypothesis_handoff, query_tools, tool_catalog
            from rd_trading_evidence import end_of_day

        train = proposal_window(QUANT_PROP_SETTING, FACTOR_PROP_SETTING, MODEL_PROP_SETTING)
        origin = batch_source or recheck or previous
        if use_history:
            meta["history_evidence"] = matching_history(
                destination, ticker, meta["market"], options.horizon, cutoff=train[1],
                question=training_question, opening_gap=opening_gap)
            meta["history_cutoff"] = train[1]
        elif origin.get("history_cutoff") == train[1]:
            meta["history_evidence"] = origin["history_evidence"]
            meta["history_cutoff"] = train[1]
        prior_research = memory_prompt(meta.get("history_evidence",[]))
        benchmark = tomllib.loads(config.read_text(encoding="utf-8"))["research"]["benchmark"]
        symbol = "SH" + ticker if ticker else symbols[0] if symbols and len(symbols) == 1 else benchmark
        fields = ["open", "high", "low", "close", "volume", "factor"]
        if ticker:
            fields.append("amount")
            fields.extend(meta["extra_features"])
            instruction += "\nExtra daily_pv fields: " + json.dumps(meta["extra_features"])
            instruction += "\nTraining coverage (exclude fields with reason): " + json.dumps(meta["feature_coverage"],ensure_ascii=False)
            if options.compare and not options.study:
                instruction += ("\nUse identical factors for every estimator. Select by lowest validation RMSE only. "
                                "Account returns measure economic value separately. The final period is withheld.")
        if opening_gap:
            fields.extend(["gap", "auctionopen"])
        catalog = tool_catalog(symbol, fields, train)
        funds = (ticker,) if ticker else ()
        query_symbols = list(symbols or [])
        if not ticker:
            if not query_symbols:
                members = Path(os.environ["RD_QLIB_PROVIDER"]) / "instruments" / (market + ".txt")
                for line in members.read_text().splitlines():
                    parts = line.split()
                    if len(parts) >= 3 and parts[1] <= train[1] and parts[2] >= train[0]:
                        query_symbols.append(parts[0].upper())
            catalog["training_bars"]["optional_symbol"] = {"pool": meta["market"], "examples": query_symbols[:20]}
            catalog.pop("archived_reports")
            catalog["research_universe"] = dict(description="查询指定训练日股票池成员及全池等权涨跌和涨跌家数",
                window=train, market=market, custom=bool(symbols), arguments={"type":"object","properties":{
                    "day":{"type":"string"},"offset":{"type":"integer","minimum":0}}})
        shared = ETFResearchAccess(trading_python, fork, reports_db, funds, end_of_day(train[1]),
                                   symbols=query_symbols, start=train[0])
        catalog.update(shared.catalog)
        training_context = dict(train=train, sample_unit="单只 ETF 的交易日" if ticker else "股票池中的证券与交易日")
        calendar = Path(os.environ["RD_QLIB_PROVIDER"]) / "calendars/day.txt"
        if calendar.is_file():
            sessions = calendar.read_text().splitlines()
            training_context["calendar_sessions"] = sum(train[0] <= day <= train[1] for day in sessions)
        if ticker or query_symbols:
            training_context["universe_members"] = 1 if ticker else len(set(query_symbols))
        if (meta.get("period_coverage", {}).get("train", {}).get("high_opens") is not None and
                meta["periods"]["train"] == train):
            training_context["high_open_sessions"] = meta["period_coverage"]["train"]["high_opens"]
        os.environ["RD_TRAINING_CONTEXT"] = json.dumps(training_context, ensure_ascii=False)
        tool_inputs = dict(provider=os.environ["RD_QLIB_PROVIDER"], python=os.getenv("RD_QLIB_PYTHON", sys.executable),
                           database=reports_db, tickers=funds, symbols=query_symbols, etf_tools=shared)
        base_brief = dict(question=instruction, ticker=ticker, market=meta["market"], train=train, tools=catalog,
                          funds=funds, cutoff=end_of_day(train[1]).isoformat())
        if prior_research:
            base_brief.update(prior_research=prior_research, memory_rule=MEMORY_RULE)
            instruction += "\n" + MEMORY_RULE + "\n" + json.dumps(prior_research,ensure_ascii=False)
        meta["research_context"] = base_brief.copy()
        meta["research_rounds"] = []
        if resume_stage:
            carry_stage(parent,destination,saved,previous,meta)

        def analyze_round(number, previous_hypothesis=None, feedback=None):
            brief = dict(base_brief, round=number, previous_hypothesis=previous_hypothesis)
            record = {"round": number}
            if feedback is not None:
                record["previous_feedback"] = feedback
                brief["previous_feedback"] = feedback
                last = meta["research_memory"][-1] if meta.get("research_memory") else prior_state
                brief["previous_handoffs"] = last.get("followups",[])
            prior = batch_source["research_rounds"][0] if batch_source and number == 1 else None
            if opening_gap:
                record["research_signature"] = research_signature(destination, brief, options.model_dump(),
                                                                   meta["source_versions"])
            if prior and design_from:
                original=dict(batch_source["research_context"],round=number,previous_hypothesis=None)
                original.pop("trading_evidence",None)
                if (research_signature(destination,original,options.model_dump(),batch_source["source_versions"])!=prior["research_signature"]
                        or any(json.loads(json.dumps(brief[k]))!=original[k] for k in ("train","ticker","market","funds","cutoff","tools"))):
                    raise ResumeError("原始训练输入、工具或配置不一致，无法复用历史调查")
                meta["design_from"]=design_from
            elif prior and record["research_signature"] != prior["research_signature"]:
                raise ResumeError("行情快照、工具、代码或实验配置已改变，请新建研究")
            meta["research_rounds"].append(record)
            def execute_queries(queries):
                return query_tools(queries, catalog, round_record=record, **tool_inputs)
            record["trading_queries"] = []
            record["trading_team"] = {"reports": {}}
            def observe(event):
                record_team_event(record, event)
                if event["type"] == "role":
                    meta["stage"] = "TradingAgents-CN 研究图 · " + event["role"]
                save()
            if prior:
                team = prior["trading_team"]
                record["trading_queries"] = prior["trading_queries"]
                meta["research_from"] = research_from
            else:
                inherited_queries = []
                team_input = brief
                if recheck and number == 1:
                    for key in ("question", "train", "tools", "cutoff", "funds", "market"):
                        archived = recheck["research_context"].get(key)
                        current = json.loads(json.dumps(brief.get(key)))
                        if key == "tools" and isinstance(archived, dict):
                            if compatible_frozen_tools(archived, current):
                                continue
                        if archived != current:
                            raise ResumeError("原轮和本轮的研究配置不一致：" + key)
                    old = recheck["research_rounds"][0]
                    inherited_queries = old["trading_queries"]
                    record["trading_queries"] = list(inherited_queries)
                    record["trading_team"] = {"reports":dict(old["trading_team"]["reports"]),
                                              "earlier_reports":dict(old["trading_team"]["earlier_reports"])}
                    if old["trading_team"].get("role_deliveries"):
                        record["trading_team"]["role_deliveries"] = dict(old["trading_team"]["role_deliveries"])
                    team_input = dict(brief, trading_recheck=dict(source_run=recheck_trading_from,
                                      queries=inherited_queries, **record["trading_team"]))
                    save()
                team = trading_team(trading_python, fork, partner, team_input, execute_queries, observe)
                team["role_timing"] = record["trading_team"].get("role_timing", {})
                for role, delivery in team.get("role_deliveries", {}).items():
                    record_team_event(record, dict(type="delivery", role=role, delivery=delivery))
                if "role_deliveries" in record["trading_team"]:
                    team["role_deliveries"] = record["trading_team"]["role_deliveries"]
                record["trading_queries"] = inherited_queries + team.pop("queries")
            record["trading_team"] = team
            brief["trading_team"] = team_context(team)
            brief["observations"] = evidence_digest(record["trading_queries"])
            archive = next((entry["result"] for entry in record["trading_queries"]
                            if entry["request"]["tool"] == "archived_reports" and "reports" in entry["result"]), None)
            if archive:
                brief["trading_evidence"] = archive
                meta["research_context"]["trading_evidence"] = archive
            proposal = dict(idea=team["reports"]["research_manager_v2"], role="research_manager_v2")
            record["proposal"] = meta["partner_proposal"] = proposal
            remember_round(destination, meta, record)
            save()
            return dict(brief, trading_proposal=proposal["idea"])

        def supplement_round(brief):
            from quantumn.orchestration.delegation import analyst_spec, delegate
            record = meta["research_rounds"][-1]
            prior = batch_source["research_rounds"][0] if batch_source and brief["round"] == 1 else None
            if prior:
                shared.restore([*record["trading_queries"],*prior.get("rd_queries",[])])
            brief["tools"] = dict(catalog, ask_analyst=analyst_spec(brief.get("funds")))
            if prior and prior.get("delegations"):
                record["delegations"] = list(prior["delegations"])

            def lookup(queries):
                return query_tools(queries, catalog, round_record=record, **tool_inputs)

            def run_team(request, execute, observe):
                meta["stage"] = "Trading 定向补查 · " + request["assigned_analyst"]
                save()
                return trading_team(trading_python, fork, partner, request, execute, observe)

            def execute_queries(queries):
                if not any(q["tool"] == "ask_analyst" for q in queries):
                    return lookup(queries)
                return [dict(request=q, result=delegate(q, brief, record, run_team, lookup, evidence_digest, save))
                        if q["tool"] == "ask_analyst" else lookup([q])[0] for q in queries]

            meta["stage"] = "RD 根据 Trading 分析选择查数工具"
            save()
            def rd_plan(context):
                batch = record["rd_search"].get("batches", 0) + 1
                def observe_plan(attempt, chars, status, reason):
                    from datetime import datetime, timezone
                    record["rd_search"].setdefault("events", []).append(dict(
                        at=datetime.now(timezone.utc).isoformat(), batch=batch, attempt=attempt,
                        prompt_chars=chars, status=status, reason=reason))
                    meta["stage"] = f"RD 第 {batch} 批查数规划 · 第 {attempt} 次 · {status}"
                    save()
                with acting_as("rd_research"):
                    return choose_rd_queries(context, APIBackend(), observe_plan)
            record["rd_search"] = {"batches": prior["rd_search"]["batches"]} if prior else {}
            record["rd_search"]["planner"] = planner
            if prior and planner == "deepagents":
                record["rd_search"]["actions"] = list(prior["rd_search"].get("actions",[]))
            record["rd_queries"] = list(prior["rd_queries"]) if prior else []
            if prior and design_from:
                record["rd_search"]=prior["rd_search"]
                save()
                return hypothesis_handoff(dict(brief,rd_search=record["rd_search"]),record["rd_queries"])
            if planner == "deepagents":
                from quantumn.orchestration.supervisor import supervise
                if __package__:
                    from .rd_proposal_tools import planner_prompt, prompt_evidence, usable_receipt
                else:
                    from rd_proposal_tools import planner_prompt, prompt_evidence, usable_receipt
                meta["stage"] = "Deep Agents 训练期调查"
                save()
                report = supervise(brief,record,execute_queries,save,prompt=planner_prompt,
                                   digest=prompt_evidence,usable=usable_receipt)
                packet = hypothesis_handoff(dict(brief, rd_search=record["rd_search"]),record["rd_queries"])
                return packet + "\n深度规划意见（仅供质疑与验证，事实以原始回执为准）\n" + report
            def save_batch(batch, entries):
                for entry in entries:
                    entry["batch"] = batch
                record["rd_queries"].extend(entries)
                record["rd_search"]["batches"] = batch
                meta["stage"] = f"RD 已完成第 {batch} 批查数，共 {len(record['rd_queries'])} 条"
                save()
            record["rd_queries"] = collect_evidence(brief, rd_plan,
                                                    execute_queries, search_log=record["rd_search"], on_batch=save_batch, on_plan=save,
                                                    initial_entries=list(record["rd_queries"]),
                                                    completed_batches=record["rd_search"].get("batches", 0))
            save()
            return hypothesis_handoff(dict(brief, rd_search=record["rd_search"]), record["rd_queries"])

        inherited = meta.get("inherited_rounds", 0)
        from quantumn.orchestration.joint import coordinate, feedback_record
        prior_state = checkpoint_memory(previous,inherited)
        loop = None
        language_instruction = ""

        def prepare_loop():
            nonlocal loop, instruction, language_instruction
            training = previous.get("training_effective", options.model_dump())
            if not resume_from and (options.trainer == "rd" or options.validation == "rd"):
                from rdagent.oai.llm_utils import APIBackend
                meta["stage"] = "RD 选择因子训练方案"
                save()
                choices = {"trainer": ["group", "linear", "ridge", "elastic", "logistic", "forest", "lightgbm"],
                           "validation": ["holdout", "expanding", "rolling"]}
                requested = {k: v for k, v in choices.items() if training[k] == "rd"}
                context = dict(question=training_question, universe=meta["market"], training_data=training_context,
                               partner=meta.get("partner_proposal", {}).get("idea"), fixed=training, choices=requested)
                if prior_research:
                    context.update(prior_research=prior_research, memory_rule=MEMORY_RULE)
                answer = json.loads(APIBackend().build_messages_and_create_chat_completion(
                    json.dumps(context, ensure_ascii=False),
                    "为本轮量化研究选择训练方案。只能从 choices 里选择。group 是按训练期相关性选单特征后五分组，"
                    "logistic 是方向分类并转为收益预测。参考 training_data 的样本单位、训练日期和可核对数量；"
                    "日历交易日和股票池成员数不能当作已有有效标签数。结合目标、时序验证与过拟合风险解释选择。"
                    "仅返回 choices 要求的字段和中文 reason。",
                    json_mode=True))
                for k, values in requested.items():
                    if answer.get(k) not in values:
                        raise ValueError("RD 返回了不支持的训练配置：" + k)
                    training[k] = answer[k]
                meta["training_reason"] = str(answer.get("reason", ""))
            meta["training_effective"] = training
            if training["trainer"] != "official":
                params = {k:training[k] for k in ("validation", "refit_days", "window_days", "horizon")}
                os.environ["RD_FACTOR_TRAINING"] = json.dumps(dict(method=training["trainer"], **params, compare=options.compare, study=options.study,
                                                                    tuning=options.tuning.model_dump(exclude_none=True)))
            instruction += "\nResearch protocol: " + json.dumps(training)
            if options.model_brief:
                instruction += "\nFor model experiments follow this architecture brief: " + options.model_brief
                os.environ["RD_MODEL_BRIEF"] = options.model_brief
            else:
                os.environ.pop("RD_MODEL_BRIEF", None)
            save()
            if resume_from:
                meta["stage"] = "恢复官方研究检查点"
                save()
                loop = QuantRDLoop.load(saved, checkout=destination / "trace")
                if resume_stage:
                    try:
                        isolate_workspaces(loop,inherited,resume_stage,destination,parent)
                    except ValueError as exc:
                        raise ResumeError(str(exc)) from exc
                if len(loop.trace.hist) != inherited+int(resume_stage=="4_record"):
                    raise ResumeError("检查点归档轮数与实验历史不一致")
                meta["experiments"] = [summary(exp,fb,i) for i,(exp,fb) in enumerate(loop.trace.hist[:inherited],1)]
                for i in range(1,inherited+1):
                    archive = parent/"reviews"/f"{i}.json"
                    if archive.is_file():
                        meta["experiments"][i-1]["source_run"] = parent.name
            else:
                loop = QuantRDLoop(QUANT_PROP_SETTING)
                loop._init_base_features(None)
            language_instruction = ("Write user-facing hypotheses, factor descriptions and review explanations in plain "
                                    "Simplified Chinese. Keep schema keys, factor identifiers, formulas and runnable code intact.")
            meta["stage"] = "运行官方研究循环"
            save()

        def observe_node(number, node, feedback=None):
            log_stage(os.environ["QUANTUMN_TRACE_DB"], trace_id, f"round.{number}.{node}")
            event = dict(round=number, node=node, at=datetime.now(timezone.utc).isoformat())
            if feedback is not None:
                event["feedback"] = feedback
                meta["research_rounds"][-1]["feedback"] = feedback
            meta.setdefault("workflow_events", []).append(event)
            save()

        async def experiment(number, packet):
            os.environ["QUANTUMN_FACTOR_EVENTS"] = str(destination / "factor_events" / str(number))
            if options.sizing != "fixed":
                from quantumn.rd_policies import register
                name = f"policies_{number}.json"
                if design_from and number==1 and saved_rounds[0].get("sizing_rules"):
                    rules=saved_rounds[0]["sizing_rules"]
                    (destination/name).write_text(json.dumps(rules,ensure_ascii=False),encoding="utf8")
                    packet+="\n本轮仓位对照方案（已登记）："+json.dumps(rules,ensure_ascii=False)
                elif not (resume_stage and number == inherited+1):
                    meta["stage"] = "RD 预登记仓位规则"
                    save()
                    rules = register(options.sizing, opening_gap, instruction+"\n"+packet,
                                     lambda context, prompt: APIBackend().build_messages_and_create_chat_completion(
                                         context, prompt, json_mode=True))
                    (destination/name).write_text(json.dumps(rules,ensure_ascii=False),encoding="utf8")
                    packet += "\n本轮仓位对照方案（已登记）：" + json.dumps(rules,ensure_ascii=False)
                meta["research_rounds"][-1]["sizing_rules"] = json.loads((destination/name).read_bytes())
                meta["stage"] = "运行官方研究循环"
                save()
            if not resume_stage or number!=inherited+1:
                loop.plan["user_instruction"] = instruction + "\n" + language_instruction
                loop.plan["research_evidence"] = packet
            if resume_stage!="4_record":
                await loop.run(loop_n=number)
            if len(loop.trace.hist) != number:
                raise RuntimeError(f"RD did not archive round {number}")
            completed, feedback = loop.trace.hist[-1]
            result = getattr(completed,"result",None)
            remember_round(destination, meta, meta["research_rounds"][-1], str(completed.hypothesis),
                           feedback_record(feedback), "" if result is None else str(result))
            meta["experiments"].append(summary(completed,feedback,number))
            meta["stage"] = f"归档第 {number} 轮研究评审"
            save()
            export_round(destination,meta,number)
            save()
            return str(completed.hypothesis), feedback

        from loguru import logger
        from rdagent.log import rdagent_logger
        if __package__:
            from .rd_progress import ProgressStorage
        else:
            from rd_progress import ProgressStorage
        progress = ProgressStorage(destination)
        rdagent_logger.other_storages.append(progress)
        sink = logger.add(progress.start, filter=lambda r: r["message"].startswith("Start Loop "))
        try:
            asyncio.run(coordinate(first=inherited + 1, last=meta["rounds"], previous=prior_state,
                                   investigate=analyze_round, supplement=supplement_round,
                                   prepare=prepare_loop, experiment=experiment, observe=observe_node,
                                   resume_stage=bool(resume_stage)))
        finally:
            logger.remove(sink)
            rdagent_logger.other_storages.remove(progress)
        new_rows = meta["experiments"][meta.get("inherited_rounds", 0):]
        if ticker and meta.get("review_period") == "valid" and any(row["metrics"] for row in new_rows):
            from rd_gap_freeze import freeze_candidate
            meta["stage"] = "冻结验证候选并独立评估后段账户"
            meta["freeze_status"] = "running"
            save()
            meta["frozen_evaluation"] = freeze_candidate(loop.trace.hist, destination, exe)
            export_round(destination,meta,meta["frozen_evaluation"]["round"])
            meta["freeze_status"] = "completed"
        if any(row["metrics"] for row in new_rows):
            meta["status"] = "completed"
        else:
            meta["status"] = "no_valid_candidate" if new_rows else "incomplete"
        meta["stage"] = "研究结束"
    except Exception as exc:
        if meta.get("freeze_status") == "running":
            meta["freeze_status"] = "failed"
        abstained = "Trading 研究图中断：研究经理依据不足，主动弃权"
        if isinstance(exc, RuntimeError) and (str(exc) == abstained or str(exc).startswith(abstained + "：")):
            meta.update(status="abstained", stage="Trading 研究经理主动弃权",
                        abstention_reason=str(exc)[len(abstained):].lstrip("：") or "本轮证据不足")
            return
        meta["status"] = "failed"
        # Only expose short, credential-free diagnostics in the browser.
        cause = type(exc).__name__
        if isinstance(exc, RuntimeError) and str(exc) == "apikey_quota_exhausted":
            cause = "模型服务额度已用尽（HTTP 429，apikey_quota_exhausted），请在服务商恢复额度后从来源实验继续。"
        if cause == "UntrustedArtifactError":
            cause = "检查点签名验证失败，请核对来源实验与本机签名密钥。"
        elif isinstance(exc, ResumeError) or (os.name == "nt" and cause == "LocalQlibConfigurationError"):
            cause = str(exc)
        elif meta.get("stage") == "自动更新 ETF 的 Trading 报告" and isinstance(exc, ValueError):
            cause = str(exc)
        elif isinstance(exc, RuntimeError) and str(exc).startswith(("Trading 研究图", "RD 查数规划连续两次")):
            cause = str(exc)
        elif meta.get("stage") == "读取 Quantumn 训练期基准行情":
            cause = "请检查三个官方研究配置的共同训练区间、基准行情及 Qlib 解释器"
        elif "docker" in (cause + str(exc)).lower():
            cause = "Docker 不可用，请检查官方 Qlib 数据准备环境"
        elif isinstance(exc, ModuleNotFoundError):
            cause = f"缺少 Python 模块 {exc.name}"
        meta["error"] = cause
        raise
    finally:
        save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--rounds", default=1, type=int)
    parser.add_argument("--planner", choices=["native","deepagents"], default="native")
    parser.add_argument("--question", default="")
    parser.add_argument("--training-options", type=json.loads, default={})
    parser.add_argument("--resume-from")
    parser.add_argument("--research-from")
    parser.add_argument("--design-from")
    parser.add_argument("--recheck-trading-from")
    parser.add_argument("--checkpoint-round", type=int)
    parser.add_argument("--resume-stage", choices=("0_direct_exp_gen","1_coding","2_running","3_feedback","4_record"))
    parser.add_argument("--use-history", action="store_true")
    parser.add_argument("--opening-gap", action="store_true")
    parser.add_argument("--strategy-mode", choices=("joint",), default="joint")
    parser.add_argument("--trading-python", type=Path)
    parser.add_argument("--reports-db", type=Path)
    parser.add_argument("--etf", choices=["588170", "588060", "515050"])
    parser.add_argument("--market", default="csi300", help="本地 Qlib instruments 名单名")
    parser.add_argument("--symbols", nargs="+", help="自选的本地 Qlib 标的，例如 SH600000 SZ000001")
    parser.add_argument("--config", type=Path, default=Path(__file__).resolve().parents[1] / "configs/research.toml")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    run(args.output_dir, args.rounds, args.question, args.config, args.strategy_mode, args.trading_python, args.reports_db,
        args.etf, args.market, args.symbols, args.training_options, args.resume_from, args.use_history, args.checkpoint_round,
        args.opening_gap, args.research_from, args.recheck_trading_from,args.planner,args.resume_stage,args.design_from)
