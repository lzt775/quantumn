"""A read-only timeline for joint research. Do not deserialize worker checkpoints here."""
from datetime import datetime, timezone

STEPS = ("trading", "rd_research", "direct_exp_gen", "coding", "running", "feedback", "record")
TITLES = ("Trading 分析", "RD 补查", "提出假设", "编写与校验", "训练与回测", "研究评审", "归档")


def checkpoints(folder):
    saved = []
    files = {f"{i}_{name}":name for i,name in enumerate(STEPS[2:])}
    for path in (folder/"trace"/"__session__").glob("*/*"):
        if path.name not in files or not path.parent.name.isdigit():
            continue
        try:
            if not path.is_file():
                continue
            stat = path.stat()
        except OSError:
            continue
        if stat.st_size:
            saved.append(dict(round=int(path.parent.name)+1, stage=files[path.name],
                              at=datetime.fromtimestamp(stat.st_mtime,timezone.utc).isoformat()))
    return sorted(saved, key=lambda s:(s["round"], STEPS.index(s["stage"])))


def stage_times(start, end):
    if not start or not end:
        return None
    try:
        delta = datetime.fromisoformat(end) - datetime.fromisoformat(start)
        return round(delta.total_seconds()*1000) if delta.total_seconds() >= 0 else None
    except (ValueError, TypeError):
        return None


def timeline(folder, run):
    events = run.get("progress", {}).get("events", [])
    records = run.get("research_rounds") or []
    workflow = run.get("workflow_events") or []
    snapshots = checkpoints(folder)
    number = max([1]+[r.get("round",1) for r in records+events+workflow+snapshots])
    latest = next((r for r in reversed(records) if r.get("round")==number),{})
    nodes = {r["node"]:r.get("at") for r in workflow if r.get("round")==number and r.get("node")}
    team = latest.get("trading_team") or {}
    spans = [s for group in team.get("role_timing",{}).values() for s in group]
    plans = (latest.get("rd_search") or {}).get("events",[])
    starts = {"trading":nodes.get("trading") or min((s["start"] for s in spans if s.get("start")),default=None),
              "rd_research":nodes.get("rd_research") or next((e.get("at") for e in plans),None)}
    ends = {"trading":nodes.get("rd_research"), "rd_research":nodes.get("prepare")}
    began, done = set(),set()
    if team or "trading" in nodes:
        began.add("trading")
    if latest.get("proposal") or "rd_research" in nodes:
        done.add("trading")
    if "rd_search" in latest or "rd_research" in nodes:
        began.add("rd_research")
    if (latest.get("rd_search") or {}).get("stop") or "prepare" in nodes:
        done.add("rd_research")
    for e in events:
        key = e.get("stage")
        if e.get("round")!=number or key not in STEPS:
            continue
        began.add(key)
        if e["kind"]=="start":
            starts[key]=e.get("at")
        if e["kind"]=="timing":
            value=e.get("value") or {}
            starts[key]=value.get("start_time") or starts.get(key)
            ends[key]=value.get("end_time") or e.get("at")
            done.add(key)
    for point in snapshots:
        if point["round"]==number:
            done.add(point["stage"])
    if run.get("resume_stage") and snapshots and snapshots[-1]["round"]==number:
        done.update(STEPS[:STEPS.index(snapshots[-1]["stage"])+1])
    if run.get("freeze_status") in ("running","failed"):
        began.add("record")
        done.discard("record")
        ends.pop("record",None)
    current = next((step for step in reversed(STEPS) if step in began or step in done),None)
    stopped = run.get("stopped_at")
    marker = folder / "cancelled"
    if not stopped and marker.is_file():
        stopped = datetime.fromtimestamp(marker.stat().st_mtime,timezone.utc).isoformat()
    if current and current not in done and run.get("status")=="cancelled":
        ends[current]=stopped
    result = []
    for key,title in zip(STEPS,TITLES):
        start,end=starts.get(key),ends.get(key)
        state = "completed" if key in done else "pending"
        if key==current and key not in done:
            state=run.get("status","running")
        result.append(dict(stage=key,title=title,state=state,start=start,end=end,
                           duration_ms=stage_times(start,end)))
    return dict(round=number,current=current,stages=result,checkpoints=snapshots,
                last_saved=snapshots[-1] if snapshots else None,
                resume_round=run.get("checkpoint_round"),resume_batches=run.get("saved_query_batches",0))
