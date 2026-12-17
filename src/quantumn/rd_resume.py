"""Branch from an RD checkpoint without replaying completed work or sharing writable output."""
import json
from pathlib import Path
from uuid import uuid4
import shutil
import psutil

STEPS = ("0_direct_exp_gen", "1_coding", "2_running", "3_feedback", "4_record")


def manager_checkpoint(meta):
    rounds = meta.get("research_rounds") or []
    if (meta.get("status")!="failed" or meta.get("review_period")!="valid"
            or meta.get("protocol_type")!="opening_gap" or len(rounds)!=1
            or not str(meta.get("error","")).startswith("Trading 研究图中断：研究经理未交付有效提案")):
        return False
    row=rounds[0]
    team=row.get("trading_team",{})
    return bool(team.get("earlier_reports",{}).get("research_manager_v2") and
                row.get("trading_queries") and not row.get("rd_queries"))


def design_checkpoint(folder,meta):
    rows=meta.get("research_rounds") or []
    if (meta.get("status") not in ("failed","cancelled") or meta.get("protocol_type")!="opening_gap"
            or meta.get("planner")!="native" or len(rows)!=1):
        return False
    row=rows[0]
    return bool(row.get("research_signature") and row.get("rd_search",{}).get("stop")
                and row.get("rd_queries") and row.get("proposal") and
                not any((folder/"trace/__session__/0"/stage).exists() for stage in STEPS))


def signed_header(path):
    # Never deserialize a worker checkpoint in the server. The worker verifies the full MAC.
    with path.open("rb") as stream:
        return stream.readline(32) == b"RDAGENT_SIGNED_PICKLE_V1\n" and len(stream.read(33)) == 33


def runner_exited(folder):
    """A missing PID or a reused one is conclusive. Missing metadata is not."""
    try:
        identity = json.loads((folder/"runner.json").read_bytes())
        return psutil.Process(identity["pid"]).create_time() != identity["started"]
    except psutil.NoSuchProcess:
        return True
    except (KeyError, TypeError, ValueError, OSError, psutil.Error):
        return False


def partial_checkpoint(folder, meta):
    if not (meta.get("status") in ("failed","cancelled") or (folder/"cancelled").is_file()
            or (meta.get("status")=="running" and runner_exited(folder))):
        return None
    rounds = meta.get("research_rounds") or []
    if not rounds or not rounds[-1].get("proposal") or not meta.get("training_effective"):
        return None
    if meta.get("protocol_type")=="opening_gap" and meta.get("review_period")!="valid":
        return None
    n = rounds[-1]["round"]-1
    directory = folder/"trace"/"__session__"/str(n)
    for name in reversed(STEPS):
        path=directory/name
        if path.is_file() and path.stat().st_size:
            if name in STEPS[2:] and not signed_header(path):
                return None
            if name=="4_record" and (meta.get("freeze_status")=="completed" or n+1 != meta.get("rounds",n+1)):
                return None
            if (meta.get("training_requested") or {}).get("sizing","fixed")!="fixed" and not (folder/f"policies_{n+1}.json").is_file():
                return None
            return path
    return None


def carry_stage(source, destination, saved, previous, meta):
    index=int(saved.parent.name)
    stage=saved.name
    if stage not in STEPS:
        raise ValueError("不支持的阶段检查点")
    meta["resume_stage"]=stage
    meta["research_rounds"]=previous["research_rounds"]
    for key in ("partner_proposal","research_memory","research_context","workflow_events","history_evidence"):
        if key in previous:
            meta[key]=previous[key]
    target=destination/"progress"
    target.mkdir(exist_ok=True)
    for path in (source/"progress").glob("*.json"):
        n,sep,rest=path.name.partition("-")
        if sep and n.isdigit() and (int(n)<index or (int(n)==index and
                any(rest.startswith(name[2:]+"-") for name in STEPS[:STEPS.index(stage)+1]))):
            shutil.copy2(path,target/path.name)
    for number in range(1,index+1+int(stage!="0_direct_exp_gen")):
        events=source/"factor_events"/str(number)
        if events.is_dir():
            shutil.copytree(events,destination/"factor_events"/str(number))
    for number in range(1,index+2):
        check=source/"formula_checks"/f"{number}.json"
        if check.is_file() and (number<=index or stage in STEPS[2:]):
            (destination/"formula_checks").mkdir(exist_ok=True)
            shutil.copy2(check,destination/"formula_checks"/check.name)
        rules=source/f"policies_{number}.json"
        if rules.is_file():
            shutil.copy2(rules,destination/rules.name)
    archived=destination/"trace"/"__session__"/str(index)
    archived.mkdir(exist_ok=True,parents=True)
    tmp=archived/"checkpoint.tmp"
    shutil.copy2(saved,tmp)
    tmp.replace(archived/stage)


def isolate_workspaces(loop, index, stage, destination, source=None):
    """Restore code before fitting, or isolate the finished workspace after fitting."""
    if loop.step_idx[index] != STEPS.index(stage)+1 or len(loop.trace.hist)!=index+int(stage=="4_record"):
        raise ValueError("检查点与轮次或阶段不匹配")
    if stage in STEPS[2:]:
        # Only completed experiment results are needed for feedback, export and freezing.
        # Never promote a partial fit. Branch into a separate directory before any writes.
        experiments = [exp for exp,_ in loop.trace.hist]
        if stage!="4_record":
            experiments.append(loop.loop_prev_out[index].get("running"))
        roots = {}
        for exp in experiments:
            ws = getattr(exp,"experiment_workspace",None)
            if ws is None or getattr(exp,"result",None) is None:
                continue
            origin = Path(ws.workspace_path).resolve()
            if origin.parent == (destination/"workspaces").resolve():
                continue
            local = source/"workspaces"/origin.name
            if local.is_dir():
                origin = local.resolve()
            if not origin.is_dir() or not origin.is_relative_to(source.parent.resolve()) or origin.parent.name!="workspaces":
                raise ValueError("已完成训练的工作区缺失，不能复用该检查点")
            if origin not in roots:
                target = destination/"workspaces"/origin.name
                shutil.copytree(origin,target,ignore=shutil.ignore_patterns("daily_pv.h5","__pycache__",".git"))
                roots[origin] = target
            ws.workspace_path=roots[origin]
        return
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
