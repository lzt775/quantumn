"""Connect Trading's research graph to the same scoped tool executor used by RD."""
import json
import os
from pathlib import Path
import subprocess

from quantumn.research_followups import evidence_brief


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
                elif kind in ("role", "report"):
                    if observe:
                        observe(message)
                elif kind == "complete":
                    if worker.wait() != 0:
                        break
                    return dict(message["result"], queries=audit)
                elif kind == "error":
                    raise RuntimeError("Trading 研究图中断：" + message["reason"])
                else:
                    raise ValueError("未知 Trading 团队消息")
            raise RuntimeError(f"Trading 研究图未完成，退出码 {worker.wait()}，详见运行日志")
        finally:
            if worker.poll() is None:
                worker.kill()


def team_context(team):
    return {"roles": team["research_audit"]["roles"], "reports": team["reports"],
            "tool_limits": team["research_audit"]["tool_limits"]}


def evidence_digest(queries):
    """Keep the pointers and gaps for every query; the original results stay in the run."""
    if __package__:
        from .rd_proposal_tools import prompt_evidence
    else:
        from rd_proposal_tools import prompt_evidence
    entries = prompt_evidence(queries)
    budget = max(200, min(1600, 18000 // max(1, len(entries))))
    for entry, query in zip(entries, queries):
        entry["role"] = query["role"]
        entry["evidence_id"] = query.get("evidence_id")
        if query.get("followup"):
            entry["followup"] = query["followup"]
        text = json.dumps(entry["result"], ensure_ascii=False)
        if len(text) > budget and entry["request"]["tool"] != "auction_segments":
            entry["result"] = {"coverage":evidence_brief(query["result"]), "excerpt":text[:budget], "truncated":True}
    return entries
