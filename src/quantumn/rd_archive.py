"""Round-level exports; keep holdout results out of the research memory."""
import json
from datetime import datetime, timezone
from math import isfinite

def summary(experiment, feedback, number):
    from quantumn.orchestration.joint import feedback_record
    result = getattr(experiment, "result", None)
    row = dict(round=number, hypothesis=str(getattr(experiment, "hypothesis", None) or ""),
               decision=feedback.decision, reason=feedback.reason, feedback=feedback_record(feedback),
               metrics="" if result is None else str(result))
    if result is not None:
        names = ("portfolio_net_pct","baseline_net_pct","gain_pp","triggers","cost_cny","changed_days",
                 "eligible_days","signal_days","blocked_days","max_drawdown_pct","gain_over_all_high_pp")
        account = {k:float(result[k]) for k in names if k in result and isfinite(float(result[k]))}
        if account:
            row["account"] = account
    ws = getattr(experiment, "experiment_workspace", None)
    if ws is not None:
        row["workspace"] = ws.workspace_path.name
    return row


def evidence_status(account):
    if account.get("changed_days") == 0:
        return "成交与基线相同"
    gain = account.get("gain_pp")
    if gain is None:
        return "缺少扣费收益对照"
    if gain == 0:
        return "扣费后持平"
    return "扣费后跑赢基线" if gain > 0 else "扣费后落后基线"


def holdout_summary(result):
    if not result:
        return {}
    if "accounts" not in result:
        return {k:result[k] for k in ("portfolio_net_pct","baseline_net_pct","gain_pp","changed_days",
                                     "cost_cny","triggers","max_drawdown_pct") if k in result}
    accounts = result["accounts"]
    return dict(portfolio_net_pct=accounts["model"]["net_pct"],
                baseline_net_pct=accounts["baseline"]["net_pct"], gain_pp=result["gain_vs_baseline_pp"],
                changed_days=accounts["model"]["actual_overlay_days"], cost_cny=accounts["model"]["fees_and_slippage"],
                signal_days=result["signal_days"], blocked_days=len(result.get("blocked_signal_dates",[])))


def export_round(folder, meta, number):
    row = meta["experiments"][number-1]
    journal = next((x for x in meta.get("research_memory",[]) if x["round"]==number),{})
    record = next((x for x in meta["research_rounds"] if x["round"]==number),{})
    frozen = meta.get("frozen_evaluation") or {}
    report = dict(run_id=folder.name, round=number, question=meta["question"], ticker=meta.get("ticker"),
                  periods=meta["periods"], review_period=meta.get("review_period","test"),
                  training=meta["training_effective"], sources=meta.get("source_versions"),
                  experiment=row, tasks=journal.get("tasks",[]), evidence_ids=journal.get("evidence_ids",[]),
                  followups=journal.get("followups",[]), repeats=journal.get("repeats",[]),
                  sizing_rules=record.get("sizing_rules",[]), resume_from=meta.get("resume_from"))
    lab = folder/"workspaces"/row.get("workspace","")/"factor_lab.json"
    if lab.is_file():
        info = json.loads(lab.read_bytes())
        report.update(selected_model=info.get("winner"), strategies=info.get("strategies"),study=info.get("study"))
    check = folder/"formula_checks"/f"{number}.json"
    if check.is_file():
        report["formula_checks"]=json.loads(check.read_bytes())
    if frozen.get("round")==number:
        report["frozen_evaluation"] = frozen
    report["archived_at"] = datetime.now(timezone.utc).isoformat()
    dest = folder/"reviews"/f"{number}.json"
    dest.parent.mkdir(exist_ok=True)
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(report,ensure_ascii=False,allow_nan=False,indent=2),encoding="utf8")
    tmp.replace(dest)
    row["archived_at"] = report["archived_at"]
