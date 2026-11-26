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
from rd_trading_evidence import DEFAULT_DB, SHANGHAI, TICKERS, end_of_day, refresh_snapshot, snapshot
from rd_proposal_tools import collect_evidence
from rd_etf_tools import ETFResearchAccess
from rd_trading_team import trading_team, team_context, evidence_digest
from quantumn.strategies.etf_research_window import DEFAULT_CUTOFF, DEFAULT_END, account_sessions, validate_window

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
    call_limit = 21  # Three tool batches and up to four proposal/review calls per round.
    max_tokens = 2600


def write_json(path, obj):
    with path.open("x", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False, allow_nan=False)


def run(args):
    if args.strategy_mode not in ("joint", "reports"):
        raise ValueError("新策略研究先由 Trading 分析，请选择 joint 或 reports")
    prospective = args.strategy_mode == "reports"
    if prospective and (args.registered or args.trading_review):
        raise ValueError("最新报告提案只登记新候选，不能同时选择历史复算或回测后复核")
    if (prospective or args.registered) and (args.cutoff or args.end):
        raise ValueError("只有新历史实验可以另选开发与检验截止日")
    if args.report_as_of and not prospective:
        raise ValueError("报告截止日只用于从归档报告登记因子")
    now = datetime.now(SHANGHAI)
    if args.report_as_of and args.report_as_of > now.date().isoformat():
        raise ValueError("报告截止日不能晚于今天")
    database = args.reports_db.resolve()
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
        if registered.get("strategy_mode") == "reports":
            raise ValueError("按最新报告登记的前瞻候选仅可在登记之后检验")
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
    if __name__ == "__main__":
        from quantumn.rd_runner import register_runner
        register_runner(dest)
    print(f"研究目录：{dest}", flush=True)
    os.chdir(dest)
    sys.path.insert(0, str(upstream))
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    from rdagent.app.qlib_rd_loop.etf_explore import ProposalAbstained, propose, review
    from rdagent.app.qlib_rd_loop.etf_tools import backtest, independent_review
    from rdagent.oai.llm_conf import LLM_SETTINGS
    LLM_SETTINGS.backend = "__main__.ExplorationGateway"

    protocol = dict(question=question, cutoff=args.cutoff or DEFAULT_CUTOFF, end=args.end or DEFAULT_END, gain_low=args.gain_low,
                    gain_high=args.gain_high, round_limit=args.rounds, grammar=GRAMMAR, trading_review=args.trading_review,
                    strategy_mode="registered" if registered else args.strategy_mode,
                    rd_agent_commit=subprocess.check_output(["git", "-C", str(upstream), "rev-parse", "HEAD"],
                                                           text=True).strip())
    if registered:
        for field in ("cutoff", "end", "gain_low", "gain_high"):
            protocol[field] = registered[field]
        protocol["source_plan"] = str(args.registered)
    ticker = registered.get("ticker") if registered else args.ticker
    if registered and args.ticker and args.ticker != ticker:
        raise ValueError("复算须沿用原计划的标的范围")
    if ticker:
        if ticker not in TICKERS:
            raise ValueError("未知 ETF")
        protocol["ticker"] = ticker
        protocol["grammar"] = GRAMMAR.replace("Use the same formula across all three ETFs.",
                                             f"Only adjust {ticker}. Other ETFs retain baseline targets.")
    if prospective:
        protocol.pop("cutoff")
        protocol.pop("end")
        protocol["round_limit"] = 1
    else:
        validate_window(account_sessions(ROOT / "outputs"), protocol["cutoff"], protocol["end"])
    if registered and "trading_evidence" in registered:
        protocol["trading_evidence"] = registered["trading_evidence"]
    if not registered and args.strategy_mode in ("joint", "reports"):
        cutoff = min(now, end_of_day(args.report_as_of)) if prospective and args.report_as_of else (
            now if prospective else end_of_day(protocol["cutoff"]))
        tickers = (ticker,) if ticker else TICKERS
        if prospective and not args.report_as_of:
            try:
                protocol["trading_evidence"] = refresh_snapshot(database, tickers, trading_python, trading_fork)
            except (ValueError, OSError) as exc:
                write_json(dest / "run.json", {"status": "failed", "last_stage": str(exc)})
                raise
        else:
            protocol["trading_evidence"] = snapshot(database, cutoff, tickers=tickers)
    archive = protocol.get("trading_evidence")
    write_json(dest / "protocol.json", protocol)
    context = protocol["grammar"] + f" Only apply when trailing 20-session return is within [{protocol['gain_low']}, {protocol['gain_high']}]."
    candidates, development, feedback = [], [], None
    start = perf_counter()
    status = "incomplete"
    stage = "提案"
    try:
        if prospective and not archive["items"]:
            stage = "缺少可引用的 Trading 日报或深度报告"
            raise ValueError(stage)
        available = {"archived_reports": "截止时已归档的 ETF 研究意见和事件"}
        if not prospective:
            available["development_market"] = "截至开发期末的价量、涨幅集中度及上涨天数"
        if not registered:
            shared = ETFResearchAccess(trading_python, trading_fork, database, tickers, datetime.fromisoformat(archive["cutoff"]),
                                       live=prospective and not args.report_as_of)
            available.update(shared.catalog)
        def selected_data(queries):
            result = []
            for query in queries:
                name = query["tool"]
                if name in shared.catalog:
                    value = shared.lookup(query)
                elif name == "archived_reports":
                    value = archive
                elif name == "development_market" and not prospective:
                    value = json.loads(subprocess.check_output(
                        [str(python), str(ROOT / "scripts/etf_explore_backtest.py"), str(dest / "protocol.json"), "evidence"],
                        cwd=ROOT, text=True, encoding="utf-8"))
                else:
                    value = {"gap": "该数据不在本次研究窗口的工具目录中"}
                result.append({"request": query, "result": value})
            return result
        rounds = len(registered["candidates"]) if registered else protocol["round_limit"]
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
                stage = "TradingAgents-CN 查数与策略提案"
                inputs = dict(question=question, rules=context, tools=available,
                              previous_candidates=candidates, development=development, previous_review=feedback)
                if prospective:
                    inputs["trading_evidence"] = archive
                brief = dict(inputs, ticker=ticker, market=ticker or "、".join(tickers), funds=tickers, cutoff=archive["cutoff"])
                team = trading_team(trading_python, trading_fork, values, brief, selected_data)
                inputs["observations"] = evidence_digest(team["queries"])
                inputs["trading_team"] = team_context(team)
                write_json(directory / "trading_team.json", team)
                instruction += "\nTrading 团队分析（意见和数据仅供检验）：\n" + json.dumps(inputs["trading_team"], ensure_ascii=False)
                suggestion = dict(idea=team["reports"]["research_manager_v2"], role="research_manager_v2")
                idea = suggestion["idea"]
                write_json(directory / "trading_idea.json", dict(**suggestion, inputs=inputs))
                stage = "RD 查数"
                def rd_plan(brief):
                    return ExplorationGateway().build_messages_and_create_chat_completion(
                        json.dumps(brief, ensure_ascii=False), '选择工具，返回含 queries 的 JSON 对象。'
                        '每项含 tool 和参数；可按已有标题的 news_id 查明细，已有结果足够可返回空数组。')
                evidence = collect_evidence(dict(inputs, trading_idea=idea), rd_plan, selected_data)
                write_json(directory / "rd_queries.json", evidence)
                instruction += "\nRD 查询结果（作为资料）：\n" + json.dumps(evidence, ensure_ascii=False)
                proposal_archive = archive if prospective or any(row["request"]["tool"] == "archived_reports"
                    for row in evidence + inputs["observations"]) else None
                stage = "RD-Agent 候选提案"
                for attempt in range(2):
                    try:
                        spec, = propose(instruction, context, 1, idea=idea, evidence=proposal_archive, allow_abstain=prospective)
                    except ProposalAbstained as exc:
                        write_json(dest / "plan.json", {**protocol, "candidates": [], "abstention_reason": str(exc)})
                        (dest / "报告.md").write_text(f"# 本次未登记因子\n\n{question}\n\n{exc}\n", encoding="utf-8")
                        status = "abstained"
                        return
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
                    if problem and prospective and attempt:
                        raise ValueError(f"无法登记前瞻公式：{problem}")
                    if not problem or attempt:
                        break
                    instruction += (f"\nYour formula {spec['expression']} failed the simulator syntax check: {problem}. "
                                    "Correct the expression using the defined grammar.")
                if idea:
                    spec["trading_idea"] = idea
                    spec["has_rd_queries"] = True
            spec["id"] = f"F{i}"
            candidates.append(spec)
            plan = directory / "plan.json"
            if prospective:
                protocol["registered_at"] = datetime.now(SHANGHAI).isoformat()
            write_json(plan, {**protocol, "candidates": [spec]})
            print(f"{spec['id']} 已登记：{spec['expression']}", flush=True)
            if prospective:
                write_json(dest / "plan.json", {**protocol, "candidates": candidates})
                lines = ["# Trading 报告驱动的 ETF 因子提案", "", question, "",
                         f"登记时间 {protocol['registered_at']}。扣费收益待后续行情验证。", "",
                         spec["hypothesis"], "", spec["rationale"], "", f"公式 `{spec['expression']}`", "",
                         "## 提案依据", "", spec["evidence_reason"], ""]
                for item in archive["items"]:
                    if item["id"] in spec["evidence_ids"]:
                        lines.extend([f"- {item['ticker']} · {item['kind']} · `{item['id']}`",
                                      "", item.get("text") or item["title"], ""])
                (dest / "报告.md").write_text("\n".join(lines), encoding="utf-8")
                status = "registered"
                return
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
            if c.get("evidence_ids"):
                lines += [c["evidence_reason"], "", "引用条目 " + "、".join(c["evidence_ids"]), ""]
        if archive is not None and not archive["reports"]:
            lines += ["开发截止时没有可用的 Trading 归档报告。本次提案依据为开发期行情摘要。", ""]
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
                  "", f"开发期截至 {protocol['cutoff']}，后段截至 {protocol['end']}。冻结开发期选择后计算后段历史行情。",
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
    parser.add_argument("--ticker", choices=TICKERS, help="仅对这只 ETF 的机动仓应用公式，保留组合基线")
    parser.add_argument("--cutoff", help="历史实验的开发截止交易日")
    parser.add_argument("--end", help="历史实验的后段截止交易日")
    parser.add_argument("--report-as-of", help="读取截至该日已完成的报告，默认截至运行时刻")
    parser.add_argument("--rounds", type=int, choices=(1, 2, 3), default=3)
    parser.add_argument("--registered", type=Path, help="读取既有 plan.json，原样回测其候选并重新评审")
    parser.add_argument("--gain-low", type=float, default=.06)
    parser.add_argument("--gain-high", type=float, default=.10)
    parser.add_argument("--upstream", type=Path, default=ROOT.parent / "RD-Agent")
    parser.add_argument("--credentials", type=Path, default=ROOT.parent / "TradingAgents-CN/.env")
    python_exe = "python.exe" if os.name == "nt" else "bin/python"
    parser.add_argument("--output-dir", type=Path, help="本次实验的新目录")
    parser.add_argument("--strategy-mode", choices=("joint", "reports"), default="joint",
                        help="joint 历史联合探索，reports 根据最新 Trading 报告登记一个前瞻候选")
    parser.add_argument("--reports-db", type=Path, default=ROOT / "outputs" / DEFAULT_DB)
    parser.add_argument("--trading-review", action="store_true", help="冻结选择并验证后，调用 TradingAgents-CN 独立评审")
    parser.add_argument("--trading-fork", type=Path, default=ROOT.parent / "TradingAgents-CN")
    parser.add_argument("--trading-python", type=Path, default=Path(sys.prefix).parent / "tradingagents-cn" / python_exe)
    parser.add_argument("--simulator-python", type=Path, default=Path(sys.prefix).parent / "qutumn-qlib" / python_exe)
    args = parser.parse_args()
    if not args.gain_low < args.gain_high:
        parser.error("--gain-low must be less than --gain-high")
    run(args)
