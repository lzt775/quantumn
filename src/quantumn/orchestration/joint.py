"""Coordinate Trading investigations with the native QuantRDLoop in one event loop."""
from typing import TypedDict

from langgraph.graph import END, START, StateGraph


class Round(TypedDict, total=False):
    number: int
    hypothesis: str | None
    feedback: dict | None
    brief: dict
    packet: str
    initialized: bool


def feedback_record(feedback):
    return {key: getattr(feedback, key, None) for key in
            ("decision", "reason", "observations", "hypothesis_evaluation", "new_hypothesis")}


async def coordinate(*, first, last, previous, investigate, supplement, prepare, experiment, observe, resume_stage=False):
    """Keep native RD history/checkpoints authoritative, including on resume."""
    if first > last:
        raise ValueError("没有可执行的研究轮次")

    async def trading(state):
        n = state["number"]
        observe(n, "trading")
        return {"brief": investigate(n, state.get("hypothesis"), state.get("feedback"))}

    async def research(state):
        observe(state["number"], "rd_research")
        return {"packet": supplement(state["brief"])}

    async def setup(state):
        observe(state["number"], "prepare")
        prepare()
        return {"initialized": True}

    async def trial(state):
        n = state["number"]
        observe(n, "experiment")
        hypothesis, feedback = await experiment(n, state["packet"])
        return {"hypothesis": hypothesis, "feedback": feedback_record(feedback)}

    async def reflect(state):
        n = state["number"]
        observe(n, "feedback", state["feedback"])
        return {"number": n + 1}

    flow = StateGraph(Round)
    for name, node in (("trading", trading), ("rd_research", research), ("prepare", setup),
                       ("experiment", trial), ("reflect", reflect)):
        flow.add_node(name, node)
    flow.add_edge(START, "prepare" if resume_stage else "trading")
    flow.add_edge("trading", "rd_research")
    flow.add_conditional_edges("rd_research", lambda s: "experiment" if s.get("initialized") else "prepare")
    flow.add_edge("prepare", "experiment")
    flow.add_edge("experiment", "reflect")
    flow.add_conditional_edges("reflect", lambda s: "trading" if s["number"] <= last else END)
    return await flow.compile().ainvoke(
        dict(number=first, hypothesis=previous.get("hypothesis"), feedback=previous.get("feedback"), packet=""),
        {"recursion_limit": 5 * (last-first+1) + 3})
