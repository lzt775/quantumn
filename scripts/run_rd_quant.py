"""Run the upstream fin_quant loop and export its trace for the local dashboard."""
import argparse
import asyncio
import json
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

from dotenv import dotenv_values, load_dotenv


def proposal_window(*settings):
    start = max(date.fromisoformat(s.train_start) for s in settings)
    end = min(date.fromisoformat(s.train_end) for s in settings)
    holdout = min(date.fromisoformat(boundary) for s in settings for boundary in (s.valid_start, s.test_start))
    end = min(end, holdout - timedelta(days=1))
    if start > end:
        raise ValueError("官方研究场景、因子及模型配置缺少共同训练期")
    return [start.isoformat(), end.isoformat()]


def run(destination, rounds, question, config, strategy_mode="independent", trading_python=None):
    config = config.resolve()
    if trading_python:
        trading_python = Path(trading_python).resolve()
    destination = destination.resolve()
    destination.mkdir(parents=True, exist_ok=False)
    upstream = Path(os.environ.get("RD_AGENT_ROOT", Path(__file__).resolve().parents[2] / "RD-Agent")).resolve()
    meta = {"status": "running", "rounds": rounds, "question": question, "strategy_mode": strategy_mode, "experiments": []}

    def save():
        tmp = destination / "run.tmp"
        tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(destination / "run.json")

    save()
    try:
        if not (upstream / "rdagent/app/qlib_rd_loop/quant.py").is_file():
            raise FileNotFoundError("RD_AGENT_ROOT 未指向包含 fin_quant 的仓库")
        os.chdir(upstream)
        sys.path.insert(0, str(upstream))
        load_dotenv(upstream / ".env", encoding="utf-8-sig")
        fork = Path(os.getenv("TRADINGAGENTS_CN_ROOT", upstream.parent / "TradingAgents-CN"))
        partner = dotenv_values(fork / ".env", encoding="utf-8-sig", interpolate=False)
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
        if os.name == "nt":
            from rd_windows import prepare
            # The upstream runner's cache key omits dates, input release and baseline configuration.
            os.environ["PICKLE_CACHE_FOLDER_PATH_STR"] = str(destination / "runner_cache")
            meta["stage"] = "准备本地 Qlib 数据"
            save()
            meta["data_inputs"] = prepare(upstream, config)
        meta["stage"] = "初始化官方研究循环"
        save()
        from rdagent.app.qlib_rd_loop.quant import QUANT_PROP_SETTING, QuantRDLoop

        meta["periods"] = {segment: [getattr(QUANT_PROP_SETTING, segment + "_start"),
                                     getattr(QUANT_PROP_SETTING, segment + "_end")]
                           for segment in ("train", "valid", "test")}
        instruction = question
        if strategy_mode == "joint":
            from rdagent.app.qlib_rd_loop.conf import FACTOR_PROP_SETTING, MODEL_PROP_SETTING
            from rdagent.app.qlib_rd_loop.etf_tools import trading_research

            meta["stage"] = "读取 Quantumn 训练期基准行情"
            save()
            train = proposal_window(QUANT_PROP_SETTING, FACTOR_PROP_SETTING, MODEL_PROP_SETTING)
            qlib_python = os.getenv("RD_QLIB_PYTHON", sys.executable)
            observed = subprocess.run([qlib_python, str(Path(__file__).with_name("rd_training_context.py")),
                                       str(config), *train], check=True,
                                      capture_output=True, encoding="utf-8")
            brief = {"question": question, "train": train,
                     "fields": ["open", "high", "low", "close", "volume", "factor"],
                     "observations": json.loads(observed.stdout)}
            meta["research_context"] = brief
            meta["stage"] = "TradingAgents-CN 研究经理提出假设"
            save()
            if trading_python is None:
                raise ValueError("联合探索需要 TradingAgents-CN 解释器")
            proposal = trading_research(trading_python, fork, partner, brief, "suggest_quant_research", "idea")
            meta["partner_proposal"] = proposal
            instruction = (question + "\nTradingAgents-CN research manager proposal (optional research hypothesis):\n"
                           + proposal["idea"] + "\nChoose, revise or replace this idea based on the research scenario.")
            meta["stage"] = "将联合提案传入官方研究循环"
            save()
        loop = QuantRDLoop(QUANT_PROP_SETTING)
        loop._init_base_features(None)
        if instruction:
            loop.plan["user_instruction"] = instruction
        meta["stage"] = "运行官方研究循环"
        save()
        asyncio.run(loop.run(loop_n=rounds))
        for experiment, feedback in loop.trace.hist:
            hypothesis = getattr(experiment, "hypothesis", None)
            result = getattr(experiment, "result", None)
            meta["experiments"].append(dict(hypothesis=str(hypothesis or ""), decision=feedback.decision,
                                            reason=feedback.reason, metrics="" if result is None else str(result)))
        if any(row["metrics"] for row in meta["experiments"]):
            meta["status"] = "completed"
        else:
            meta["status"] = "no_valid_candidate" if meta["experiments"] else "incomplete"
        meta["stage"] = "研究结束"
    except Exception as exc:
        meta["status"] = "failed"
        # Only expose short, credential-free diagnostics in the browser.
        cause = type(exc).__name__
        if os.name == "nt" and cause == "LocalQlibConfigurationError":
            cause = str(exc)
        elif meta.get("stage") == "TradingAgents-CN 研究经理提出假设":
            cause = "请检查 TradingAgents-CN 解释器、模型配置、网关连通性和提案返回值"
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
    parser.add_argument("--rounds", choices=(1, 2, 3), default=1, type=int)
    parser.add_argument("--question", default="")
    parser.add_argument("--strategy-mode", choices=("joint", "independent"), default="independent")
    parser.add_argument("--trading-python", type=Path)
    parser.add_argument("--config", type=Path, default=Path(__file__).resolve().parents[1] / "configs/research.toml")
    args = parser.parse_args()
    run(args.output_dir, args.rounds, args.question, args.config, args.strategy_mode, args.trading_python)
