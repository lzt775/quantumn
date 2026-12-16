"""Resume completed RD design/coding steps without replaying the team or reusing a partial fit."""
from pathlib import Path
from uuid import uuid4
import shutil

STEPS = ("0_direct_exp_gen", "1_coding")


def partial_checkpoint(folder, meta):
    if not (meta.get("status") in ("failed","cancelled") or (folder/"cancelled").is_file()):
        return None
    rounds = meta.get("research_rounds") or []
    if not rounds or not rounds[-1].get("proposal") or not meta.get("training_effective"):
        return None
    if meta.get("protocol_type")=="opening_gap" and meta.get("review_period")!="valid":
        return None
    n = rounds[-1]["round"]-1
    directory = folder/"trace"/"__session__"/str(n)
    if any((directory/k).is_file() and (directory/k).stat().st_size for k in ("2_running","3_feedback","4_record")):
        return None
    for name in reversed(STEPS):
        path=directory/name
        if path.is_file() and path.stat().st_size:
            return path
    return None


def carry_stage(source, destination, saved, previous, meta):
    index=int(saved.parent.name)
    stage=saved.name
    if stage not in STEPS:
        raise ValueError("不支持的阶段检查点")
    meta["resume_stage"]=stage
    meta["research_rounds"]=previous["research_rounds"]
    for key in ("partner_proposal","research_memory","research_context","workflow_events"):
        if key in previous:
            meta[key]=previous[key]
    target=destination/"progress"
    target.mkdir(exist_ok=True)
    for path in (source/"progress").glob("*.json"):
        n,sep,rest=path.name.partition("-")
        if sep and n.isdigit() and (int(n)<index or (int(n)==index and
                any(rest.startswith(name[2:]+"-") for name in STEPS[:STEPS.index(stage)+1]))):
            shutil.copy2(path,target/path.name)
    if stage=="1_coding":
        events=source/"factor_events"/str(index+1)
        if events.is_dir():
            shutil.copytree(events,destination/"factor_events"/str(index+1))
    archived=destination/"trace"/"__session__"/str(index)
    archived.mkdir(exist_ok=True,parents=True)
    tmp=archived/"checkpoint.tmp"
    shutil.copy2(saved,tmp)
    tmp.replace(archived/stage)


def isolate_workspaces(loop, index, stage, destination):
    """Only rebuild the checkpoint's injected source, never copy a half-written MLflow run."""
    if loop.step_idx[index] != STEPS.index(stage)+1 or len(loop.trace.hist)!=index:
        raise ValueError("检查点与轮次或阶段不匹配")
    state=loop.loop_prev_out[index]
    pending=[state["direct_exp_gen"]["exp_gen"]]
    if stage=="1_coding":
        pending.append(state["coding"])
    seen=set()
    while pending:
        exp=pending.pop()
        if exp is None or id(exp) in seen:
            continue
        seen.add(id(exp))
        pending.extend(getattr(exp,"based_experiments",[]) or [])
        for ws in [getattr(exp,"experiment_workspace",None),*(getattr(exp,"sub_workspace_list",[]) or [])]:
            if ws is None or id(ws) in seen:
                continue
            seen.add(id(ws))
            ws.workspace_path=Path(destination)/"workspaces"/uuid4().hex
            ws.inject_files(**dict(ws.file_dict or {}))
