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
            kwargs = {"source":req.source} if req.source!="auto" and key in req.tools else {}
            result = query(root, key, symbol, str(req.start), str(req.end), **kwargs)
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
        parent = "holdings" if "holdings" in state["plan"]["tools"] else "weights"
        if key == parent and rows and state["plan"]["drill"]:
            latest = max(row["date"] for row in rows)
            field = "weight_pct" if key == "weights" else "占净值比例"
            candidates = sorted((r for r in rows if r["date"] == latest),
                                key=lambda r: float(r.get(field) or 0), reverse=True)
            targets = set()
            follow = state["plan"]["follow"]
            for row in candidates:
                if len(targets) >= state["plan"]["drill"]:
                    break
                code = row["symbol"][2:] if key == "weights" else str(row["股票代码"]).zfill(6)
                if not code.isdigit() or code=="000000" or not code.startswith(("60","68","00","30")):
                    continue
                target = resolve(("SH" if code.startswith("6") else "SZ")+code)
                if target not in targets:
                    targets.add(target)
                    todo.extend((tool,target) for tool in follow)
            basis = "指数权重" if key == "weights" else "持仓权重"
            notes.append(f"按 {latest} {basis}选取 {len(targets)} 只沪深股票。数据日期不代表公告日，仅用于回溯调查。")
        if key=="daily" and any(r.get("basis_warning") for r in rows):
            notes.append(f"{symbol} 场内价格存在跳变，暂不计算不复权区间涨跌幅。")
        elif key in ("daily","local","nav","qfq","hfq","us_daily") and len(rows)>1:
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
    tasks = len(plan.get("tools",[])) + plan.get("drill",0)*len(plan.get("follow",[]))
    return graph(root,req,submit,progress).invoke(dict(plan=plan, evidence=[], findings=[]),
                                                  {"recursion_limit": 2*tasks+6})
