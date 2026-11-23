"""Run question-driven, bounded ETF research against qutumn's historical simulator."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter
from uuid import uuid4

from dotenv import dotenv_values
from rdagent_etf_parity import Gateway, ROOT

QUESTION = "同样近20个交易日上涨约8%，逐日上涨和集中在一两天跳涨，哪种路径更适合保留机动仓？"
GRAMMAR = """Each candidate must have ONE executable boolean expression for reducing the tactical sleeve.
Inputs: r = daily simple return from split-adjusted close, amount = daily traded amount in CNY.
Use arithmetic +,-,*,/, numeric literals,
comparisons >,<,>=,<= and boolean combinations and/or (also &&/||); functions ABS(x), POS(x) (positive part), SUM(x,n),
MAX(x,n), MIN(x,n), MEAN(x,n), STD(x,n). n is a literal integer from 2 to 20. Trailing windows
include today's close. LAG(x,n) shifts into the past by 1 to 20 sessions. For nonoverlapping
comparisons explicitly lag the historical window. No other names, operators, code or future data.
MAX and MIN take a series and integer rolling window only. Do not use scalar MAX or MIN.
When testing a ratio with a positive denominator, cross multiplication is supported.
Each formula runs independently per ETF. Within the return band, if true cut HALF the discretionary
sleeve from the frozen daily target into cash; otherwise retain the baseline target. The 10% target
core and 5 percentage point rebalance band remain. Orders execute at the next open including costs.
Use the same formula across all three ETFs. Do not propose indicators requiring other inputs."""


class ExplorationGateway(Gateway):
    calls = []
    settings = {}
    call_limit = 12  # Proposal and review, each with at most one correction per round.
    max_tokens = 2600


def write_json(path, obj):
    with path.open("x", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False, allow_nan=False)


def run(args):
    upstream = args.upstream.resolve()
    python = args.simulator_python.resolve()
    if not python.is_file():
        raise ValueError(f"找不到回测解释器 {python}，可用 --simulator-python 指定")
    if not (upstream / "rdagent/app/qlib_rd_loop/etf_explore.py").is_file():
        raise ValueError("请指定带 ETF 探索模块的 RD-Agent fork 工作目录")
    values = dotenv_values(args.credentials.resolve(), encoding="utf-8-sig", interpolate=False)
    for key in ("ETF_LLM_API_KEY", "ETF_LLM_MODEL", "ETF_LLM_BASE_URL", "ETF_LLM_THINKING"):
        ExplorationGateway.settings[key] = os.environ.get(key) or values.get(key)
        if not ExplorationGateway.settings[key] and key != "ETF_LLM_THINKING":
            raise ValueError(f"缺少 {key}")
    registered = None
    if args.registered:
        args.registered = args.registered.resolve()
        registered = json.loads(args.registered.read_text(encoding="utf-8"))
        candidates = registered["candidates"]
        if not 1 <= len(candidates) <= 3 or [c["id"] for c in candidates] != [f"F{i+1}" for i in range(len(candidates))]:
            raise ValueError("计划应包含一到三个有序候选")
        question = registered["question"]
    else:
        question = args.question or (input(f"研究问题（回车采用：{QUESTION}）\n> ").strip() if sys.stdin.isatty() else "") or QUESTION
    dest = (args.output_dir or ROOT / "outputs/rdagent_exploration" / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ_") + uuid4().hex[:8])).resolve()
    trading_python = args.trading_python.resolve()
    trading_fork = args.trading_fork.resolve()
    dest.mkdir(parents=True)
    print(f"研究目录：{dest}", flush=True)
    os.chdir(dest)
    sys.path.insert(0, str(upstream))
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    from rdagent.app.qlib_rd_loop.etf_explore import propose, review
    from rdagent.app.qlib_rd_loop.etf_tools import backtest, independent_review, suggest_strategy
    from rdagent.oai.llm_conf import LLM_SETTINGS
    LLM_SETTINGS.backend = "__main__.ExplorationGateway"

    protocol = dict(question=question, cutoff="2026-09-16", end="2026-11-17", gain_low=args.gain_low,
                    gain_high=args.gain_high, round_limit=args.rounds, grammar=GRAMMAR, trading_review=args.trading_review,
                    strategy_mode="registered" if registered else args.strategy_mode,
                    rd_agent_commit=subprocess.check_output(["git", "-C", str(upstream), "rev-parse", "HEAD"],
                                                           text=True).strip())
    if registered:
        for field in ("cutoff", "end", "gain_low", "gain_high"):
            protocol[field] = registered[field]
        protocol["source_plan"] = str(args.registered)
    write_json(dest / "protocol.json", protocol)
    context = GRAMMAR + f" Only apply when trailing 20-session return is within [{protocol['gain_low']}, {protocol['gain_high']}]."
    candidates, development, feedback = [], [], None
    start = perf_counter()
    status = "incomplete"
    stage = "提案"
    try:
        if protocol["strategy_mode"] == "joint":
            stage = "开发期行情摘要"
            evidence = json.loads(subprocess.check_output(
                [str(python), str(ROOT / "scripts/etf_explore_backtest.py"), str(dest / "protocol.json"), "evidence"],
                cwd=ROOT, text=True, encoding="utf-8"))
        rounds = len(registered["candidates"]) if registered else args.rounds
        for i in range(1, rounds + 1):
            directory = dest / f"round-{i}"
            directory.mkdir()
            instruction = question
            if feedback:
                instruction += "\nPrevious development evidence and feedback (avoid duplicate formulas):\n" + json.dumps(
                    dict(previous=candidates, results=development, review=feedback), ensure_ascii=False)
            if registered:
                spec = registered["candidates"][i-1].copy()
            else:
                idea = None
                if args.strategy_mode == "joint":
                    stage = "TradingAgents-CN 策略提案"
                    inputs = dict(question=question, rules=context, market=evidence,
                                  previous_candidates=candidates, development=development, previous_review=feedback)
                    suggestion = suggest_strategy(trading_python, trading_fork, values, inputs)
                    idea = suggestion["idea"]
                    write_json(directory / "trading_idea.json", dict(**suggestion, inputs=inputs))
                stage = "RD-Agent 候选提案"
                for attempt in range(2):
                    try:
                        spec, = propose(instruction, context, 1, idea=idea)
                    except ValueError as exc:
                        if attempt:
                            raise
                        instruction += f"\nReturn only the requested JSON schema. Previous format error: {exc}"
                        continue
                    check = subprocess.run(
                        [str(python), str(ROOT / "scripts/etf_explore_backtest.py"), str(dest / "protocol.json"), "check-expression"],
                        input=json.dumps({"expression": spec["expression"]}), capture_output=True, text=True,
                        encoding="utf-8", check=True)
                    problem = json.loads(check.stdout).get("error")
                    if not problem or attempt:
                        break
                    instruction += (f"\nYour formula {spec['expression']} failed the simulator syntax check: {problem}. "
                                    "Correct the expression using the defined grammar.")
                if idea:
                    spec["trading_idea"] = idea
            spec["id"] = f"F{i}"
            candidates.append(spec)
            plan = directory / "plan.json"
            write_json(plan, {**protocol, "candidates": [spec]})
            print(f"{spec['id']} 已登记：{spec['expression']}", flush=True)
            stage = "开发期回测"
            metrics = backtest(ROOT, python, plan, "development")
            if not development:
                development.append(metrics[0])
            development.extend(metrics[1:])
            if registered and i < rounds:
                continue
            stage = "开发期评审"
            feedback = review(question, candidates, development, feedback)
            write_json(directory / "review.json", feedback)
            if not feedback["continue_research"]:
                break
        # The selected candidate is frozen in review.json before the later-period worker is started.
        plan = dest / "plan.json"
        write_json(plan, {**protocol, "candidates": candidates, "development_selection": feedback["selected"]})
        stage = "后段验证"
        later = backtest(ROOT, python, plan, "validation")
        lines = ["# ETF 因子探索", "", question, "", f"行情与基线输入：`{development[0]['data_source']}`。", "",
                 "## 登记的规则", ""]
        for c in candidates:
            lines += [f"### {c['id']}", ""]
            if c.get("trading_idea"):
                decision = {"adopt": "采纳", "adapt": "修改", "independent": "另提策略"}[c["idea_decision"]]
                lines += ["TradingAgents-CN 的假设", "", c["trading_idea"], "",
                          f"RD-Agent 的决定（{decision}）", "", c["idea_reason"], ""]
            lines += [c["hypothesis"], "", f"登记公式 `{c['expression']}`", ""]
        lines += ["", "成交按公式执行。窗口都截至当日，短窗与长窗可能重叠。外层涨幅用拆分调整价格计算复合收益；"
                  "候选中的 SUM(r,20) 是额外的简单收益之和条件。", "",
                  "## 开发期模型评审", "", feedback["assessment"], "",
                  "冻结选择：" + str(feedback["selected"] or "弃权"), "后续问题：" + feedback["next_question"], "",
                  "## 同一历史账户的分段结果", "",
                  "| 区间 | 方案 | 扣费收益 % | 比基线多赚百分点 | 最大回撤 % | 费用含滑点（元） |",
                  "|---|---|---:|---:|---:|---:|"]
        for label, rows in (("开发", development), ("后段", later)):
            for row in rows:
                if "error" in row:
                    lines.append(f"| {label} | {row['id']} | 失败 {row['error']} | — | — | — |")
                else:
                    lines.append(f"| {label} | {row['id']} | {row['net_pct']:.3f} | {row['gain_pp']:+.3f} | "
                                 f"{row['max_drawdown_pct']:.3f} | {row['cost_cny']:.2f} |")
        lines += ["", "## 后段分基金结果", "",
                  "| 方案 | ETF | 信号触发次数 | 相对基线的分段增量盈亏（元） |",
                  "|---|---|---:|---:|"]
        for row in later[1:]:
            if "error" not in row:
                for code, count in row["triggers"].items():
                    lines.append(f"| {row['id']} | {code} | {count} | {row['pnl_delta_cny'][code]:+.2f} |")
        lines += ["", "后段继承各账户开发期末的份额和现金。即使后段没有新信号，也可能有持仓延续产生的盈亏差。",
                  "", "开发期截至 2026-09-16。后段为此前已研究过的历史行情，仅在冻结选择后计算。",
                  "分 ETF 增量盈亏、触发次数、最差月和换手见对应阶段的 metrics.json。"]
        (dest / "报告.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        status = "completed" if any("error" not in row for row in development[1:]) else "no_valid_candidate"
        if args.trading_review and status == "completed":
            stage = "独立风险复核"
            experiment = dict(question=question, candidates=candidates, frozen_selection=feedback["selected"],
                              cutoff=protocol["cutoff"], end=protocol["end"], development=development, validation=later)
            try:
                opinion = independent_review(trading_python, trading_fork, values, experiment)
            except (ValueError, OSError, subprocess.SubprocessError):
                status = "review_failed"
                raise
            write_json(dest / "trading_review.json", opinion)
            with (dest / "报告.md").open("a", encoding="utf-8") as report:
                report.write("\n## TradingAgents-CN 独立风险复核\n\n" + opinion["assessment"] + "\n")
        print(dest / "报告.md")
    finally:
        write_json(dest / "run.json", {"status": status, "last_stage": stage, "seconds": round(perf_counter()-start, 2),
                                       "calls": ExplorationGateway.calls})
    if status != "completed":
        raise SystemExit("全部候选均未能计算，请查看报告与登记计划。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--question", help="希望 Agent 探索的价量路径问题")
    parser.add_argument("--rounds", type=int, choices=(1, 2, 3), default=3)
    parser.add_argument("--registered", type=Path, help="读取既有 plan.json，原样回测其候选并重新评审")
    parser.add_argument("--gain-low", type=float, default=.06)
    parser.add_argument("--gain-high", type=float, default=.10)
    parser.add_argument("--upstream", type=Path, default=ROOT.parent / "RD-Agent")
    parser.add_argument("--credentials", type=Path, default=ROOT.parent / "TradingAgents-CN/.env")
    python_exe = "python.exe" if os.name == "nt" else "bin/python"
    parser.add_argument("--output-dir", type=Path, help="本次实验的新目录")
    parser.add_argument("--strategy-mode", choices=("joint", "independent"), default="joint",
                        help="joint 联合提出策略，independent 由 RD-Agent 独立探索")
    parser.add_argument("--trading-review", action="store_true", help="冻结选择并验证后，调用 TradingAgents-CN 独立评审")
    parser.add_argument("--trading-fork", type=Path, default=ROOT.parent / "TradingAgents-CN")
    parser.add_argument("--trading-python", type=Path, default=Path(sys.prefix).parent / "tradingagents-cn" / python_exe)
    parser.add_argument("--simulator-python", type=Path, default=Path(sys.prefix).parent / "qutumn-qlib" / python_exe)
    args = parser.parse_args()
    if not args.gain_low < args.gain_high:
        parser.error("--gain-low must be less than --gain-high")
    run(args)
