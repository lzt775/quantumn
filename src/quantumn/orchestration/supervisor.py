"""Plan within the current RD training window. No live-workspace tool is attached."""
from threading import Lock

from quantumn.research_followups import request_key
from .investigator import RULES, build_model, build_planner


def supervise(brief, record, execute, save, *, prompt, digest, usable, model_factory=build_model):
    """Share immutable receipts. Serialize access to the RD journal and its Trading worker."""
    lock = Lock()
    search = record["rd_search"]
    journal = search.setdefault("actions", [])
    audit = record["rd_queries"]
    funds = brief.get("funds", ())
    fund = funds[0] if len(funds)==1 else None

    def entries():
        for group, prefix in (("trading_queries","Trading"),("rd_queries","RD")):
            for i, row in enumerate(record[group],1):
                yield dict(row, evidence_id=row.get("evidence_id") or f"{prefix}-{i}")

    def check(tool: str, arguments: dict, purpose: str = "") -> dict:
        """执行当前研究目录里的工具，参数为对象。read_evidence 可按编号分页。ask_analyst 可定向请 Trading 核实争议。"""
        if tool not in brief["tools"]:
            return {"error":"只能使用本轮研究目录中的工具"}
        query = dict(tool=tool, arguments=arguments)
        with lock:
            key = request_key(query,fund)
            existing = next((r for r in entries() if request_key(r["request"],fund)==key),None)
            if existing is None:
                row, = execute([query])
                existing = dict(row,evidence_id=row.get("evidence_id") or f"RD-{len(audit)+1}")
                if purpose:
                    existing["purpose"] = purpose
                audit.append(existing)
                search["batches"] = search.get("batches",0)+1
                action = "delegate" if tool=="ask_analyst" else "query"
            else:
                action = "reuse"
            journal.append(dict(action=action,tool=tool,evidence_id=existing["evidence_id"],
                                **({"purpose": purpose} if purpose else {})))
            save()
            return digest([existing])[0]

    def cite(evidence_ids: list[str], reason: str) -> dict:
        """提交拟交给 RD 的证据编号与研究依据。引用原始回执，不能引用角色判断或未命中的查询。"""
        with lock:
            valid = {e["evidence_id"] for e in entries() if usable(e)}
            missing = sorted(set(evidence_ids)-valid)
            if missing or not evidence_ids or not reason.strip():
                return dict(error="需要有效原始回执和说明",invalid=missing)
            search.update(relied_on=list(dict.fromkeys(evidence_ids)), reason=reason)
            save()
            return dict(accepted=search["relied_on"])

    instructions = RULES + ("\n你负责 RD 实验前调研。仅使用 check 访问本轮目录和回执。"
        "arguments 是该工具的参数对象。用 purpose 简述要核实的具体事实。例如 check(tool='read_evidence',arguments={'evidence_id':'实际编号'},purpose='核对原文日期')。"
        "优先复用 Trading 回执。争议需要分析师解释时调用 ask_analyst。"
        "严守训练窗口，不读取验证期和评估期。只提出可证伪的假设，不编造训练结果。"
        "最终调用 cite 登记依据；无证据则明确写出缺口。")
    if "market_query" in brief["tools"]:
        from quantumn.tools.session import GUIDE
        instructions = instructions.replace("read_original", "market_original") + "\n通过 check 调用。" + GUIDE
    materials = prompt(dict(brief,prior_tool_results=digest(audit)),22000)
    agent = build_planner([check,cite], instructions, model_factory)
    for state in agent.stream({"messages":[{"role":"user","content":materials}]},stream_mode="values"):
        search["todos"] = state.get("todos",[])
        save()
    report = state["messages"][-1].text
    if not report.strip():
        raise ValueError("深度规划没有交付正文，已保留查询回执")
    search.update(report=report,stop="深度规划结束",batches=search.get("batches",0),
                  evidence_status="cited" if search.get("relied_on") else "uncited")
    save()
    return report if search.get("relied_on") else "未登记有效原始回执，以下意见只能作为待验证假设。\n"+report
