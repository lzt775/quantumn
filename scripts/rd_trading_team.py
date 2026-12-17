"""Connect Trading's research graph to the same scoped tool executor used by RD."""
import json
import os
from pathlib import Path
import subprocess
from datetime import datetime, timezone

from quantumn.auction_role_facts import receipt_observations


def record_team_event(record, event):
    """Update the live research round before the next worker request is acknowledged."""
    team = record["trading_team"]
    kind = event["type"]
    if kind == "roster":
        team["expected_roles"] = event["roles"]
    elif kind == "role":
        active = team.setdefault("active_roles", [])
        if event["role"] not in active:
            active.append(event["role"])
            team.setdefault("role_timing", {}).setdefault(event["role"], []).append(
                {"start": datetime.now(timezone.utc).isoformat()})
        team["active_role"] = event["role"]
    elif kind == "usage":
        uses = team.setdefault("receipt_uses", {}).setdefault(event["evidence_id"], [])
        use = dict(role=event["role"], trigger=event["trigger"])
        if use not in uses:
            uses.append(use)
    elif kind == "fact_review":
        audit = team.setdefault("research_audit", {})
        audit.setdefault("fact_reviews", {}).setdefault(event["role"], []).append(event["review"])
    elif kind == "report":
        role = event["role"]
        active = team.setdefault("active_roles", [])
        if role in active:
            active.remove(role)
            team["role_timing"][role][-1]["end"] = datetime.now(timezone.utc).isoformat()
        if active:
            team["active_role"] = active[-1]
        else:
            team.pop("active_role", None)
        if role in team["reports"]:
            team.setdefault("earlier_reports", {}).setdefault(role, team["reports"][role])
        team["reports"][role] = event["text"]
    elif kind in ("query", "delivery"):
        if kind == "query":
            entry = event["entry"]
            record["trading_queries"].append(entry)
            role = entry["role"]
            incoming = {"facts": receipt_observations(entry.get("evidence_id"), entry)}
        else:
            role, incoming = event["role"], event["delivery"]
        delivery = team.setdefault("role_deliveries", {}).setdefault(
            role, {"status":"in_progress", "facts":[], "sections":[], "pending":[]})
        # A role can read a shared receipt or revise its sections after a fact check.
        # Facts accumulate; sections and pending questions are a replaceable snapshot.
        facts = {fact["id"]: fact for fact in delivery["facts"]}
        facts.update((fact["id"], fact) for fact in incoming.get("facts", []))
        delivery.update(incoming, facts=list(facts.values()))


def trading_team(python, fork, credentials, brief, execute, observe=None):
    env = dict(os.environ, PYTHONUTF8="1")
    env["PYTHONPATH"] = os.pathsep.join((str(Path(__file__).resolve().parents[1] / "src"), env.get("PYTHONPATH", "")))
    env.update({k: v for k, v in credentials.items() if k.startswith("ETF_LLM_") and v and not env.get(k)})
    cmd = [str(python), str(fork / "cli/local_etf_research.py"), "--quant-team"]
    with subprocess.Popen(cmd, cwd=fork, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          encoding="utf-8", text=True) as worker:
        def send(value):
            worker.stdin.write(json.dumps(value, ensure_ascii=False, allow_nan=False) + "\n")
            worker.stdin.flush()

        audit = []
        roster = []
        try:
            send(brief)
            for line in worker.stdout:
                message = json.loads(line)
                kind = message["type"]
                if kind == "query":
                    entry, = execute([message["request"]])
                    audit.append(dict(entry, role=message["role"], evidence_id=message.get("evidence_id"),
                                      **({"followup":message["followup"]} if message.get("followup") else {})))
                    if observe:
                        observe(dict(type="query", entry=audit[-1]))
                    send(entry["result"])
                elif kind in ("roster", "role", "report", "delivery", "fact_review", "usage"):
                    if kind == "roster":
                        roster = message["roles"]
                    if observe:
                        observe(message)
                elif kind == "complete":
                    if worker.wait() != 0:
                        break
                    return dict(message["result"], queries=audit, expected_roles=roster)
                elif kind == "error":
                    raise RuntimeError("Trading 研究图中断：" + message["reason"])
                else:
                    raise ValueError("未知 Trading 团队消息")
            raise RuntimeError(f"Trading 研究图未完成，退出码 {worker.wait()}，详见运行日志")
        finally:
            if worker.poll() is None:
                worker.kill()


def team_context(team):
    context = {"roles": team["research_audit"]["roles"], "reports": {k:v.partition("\n待处理：")[0] for k,v in team["reports"].items()},
               "tool_limits": team["research_audit"]["tool_limits"]}
    if team.get("role_deliveries"):
        context["role_deliveries"] = team["role_deliveries"]
    return context


def evidence_digest(queries):
    """Keep the pointers and gaps for every query; the original results stay in the run."""
    if __package__:
        from .rd_proposal_tools import prompt_evidence
    else:
        from rd_proposal_tools import prompt_evidence
    return prompt_evidence(queries, prefix="Trading")
