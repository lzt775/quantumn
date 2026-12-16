"""Bounded, evidence-driven follow-ups. Model jobs keep their native lifecycle."""
from typing import TypedDict
from langgraph.graph import StateGraph, START, END

from quantumn.tools.market import query, TOOLS
from .router import resolve


class State(TypedDict, total=False):
    plan: dict
    pending: list
    evidence: list
    findings: list
    job: dict


def graph(root, req, submit, progress):
    def collect(state):
        todo = state["pending"].copy()
        key, symbol = todo.pop(0)
        progress(TOOLS[key].title + " · " + symbol)
        try:
            result = query(root, key, symbol, str(req.start), str(req.end))
        except ValueError as exc:
            result = dict(tool=key, symbol=symbol, status="invalid_parameters", rows=[], count=0,
                          warnings=[str(exc)])
        return dict(pending=todo, evidence=[*state["evidence"], result])

    def review(state):
        packet = state["evidence"][-1]
        rows, key, symbol = packet["rows"], packet["tool"], packet["symbol"]
        todo, notes = state["pending"].copy(), state["findings"].copy()
        if not rows:
            notes.append(f"{symbol} {TOOLS[key].title}未获得可用数据，详见渠道记录")
        if key == "holdings" and rows and state["plan"]["drill"]:
            latest = max(row["date"] for row in rows)
            candidates = sorted((r for r in rows if r["date"] == latest),
                                key=lambda r: float(r.get("占净值比例") or 0), reverse=True)
            for row in candidates:
                if len([t for t in todo if t[0]=="news"]) >= state["plan"]["drill"]:
                    break
                code = str(row["股票代码"]).zfill(6)
                if not code.startswith(("60","68","00","30")):
                    continue
                target = resolve(("SH" if code.startswith("6") else "SZ")+code)
                if ("news", target) not in todo:
                    todo.append(("news", target))
            notes.append(f"按 {latest} 披露持仓的权重选择沪深股票查新闻。季度末不代表公告日，仅用于回溯调查。")
        if key=="daily" and any(r.get("basis_warning") for r in rows):
            notes.append(f"{symbol} 场内价格存在跳变，暂不计算不复权区间涨跌幅。")
        elif key in ("daily","local","nav","qfq","hfq") and len(rows)>1:
            field = "unit_nav" if key=="nav" else "close"
            first,last = rows[0],rows[-1]
            if first[field] > 0:
                change = last[field]/first[field]-1
                notes.append(f"{symbol} {TOOLS[key].title} · {first['date']} 至 {last['date']} 变化 {change:+.2%}，未计交易费用")
        return dict(pending=todo,findings=notes)

    builder = StateGraph(State)
    builder.add_node("route",lambda s: dict(pending=[(k,s["plan"]["symbol"]) for k in s["plan"].get("tools",[])]))
    builder.add_node("collect",collect)
    builder.add_node("review",review)
    builder.add_node("dispatch",lambda s: dict(job=submit(s["plan"])))
    builder.add_edge(START,"route")
    builder.add_conditional_edges("route", lambda s:"collect" if s["pending"] else "dispatch", ["collect","dispatch"])
    builder.add_edge("collect","review")
    builder.add_conditional_edges("review", lambda s:"collect" if s["pending"] else END, ["collect",END])
    builder.add_edge("dispatch",END)
    return builder.compile()


def execute(root, req, plan, submit, progress):
    return graph(root,req,submit,progress).invoke(dict(plan=plan, evidence=[], findings=[]),
                                                  {"recursion_limit": 60})
