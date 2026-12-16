import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

from quantumn.orchestration.joint import coordinate
from quantumn.rd_resume import partial_checkpoint, carry_stage, isolate_workspaces


def test_partial_resume_does_not_run_upstream_again(tmp_path):
    meta = dict(status="cancelled", research_rounds=[dict(round=1,proposal={"idea":"x"})],
                training_effective={"trainer":"ridge"})
    source = tmp_path/"old"
    session = source/"trace/__session__/0"
    session.mkdir(parents=True)
    (session/"0_direct_exp_gen").write_bytes(b"design")
    assert partial_checkpoint(source,meta).name=="0_direct_exp_gen"
    saved = session/"1_coding"
    saved.write_bytes(b"code")
    assert partial_checkpoint(source,meta)==saved
    assert not partial_checkpoint(source,dict(meta,status="running"))
    (source/"progress").mkdir()
    for stage in ("coding","running"):
        (source/"progress"/f"0-{stage}-start.json").write_text("{}")
    dest = tmp_path/"new"
    dest.mkdir()
    next_meta={}
    carry_stage(source,dest,saved,meta,next_meta)
    assert (dest/"progress/0-coding-start.json").exists()
    assert not (dest/"progress/0-running-start.json").exists()
    assert next_meta["research_rounds"]==meta["research_rounds"]
    ws=SimpleNamespace(workspace_path=source,file_dict={"factor.py":"code"},inject_files=Mock())
    exp=SimpleNamespace(experiment_workspace=ws,sub_workspace_list=[ws])
    loop=SimpleNamespace(step_idx={0:2},trace=SimpleNamespace(hist=[]),
                         loop_prev_out={0:dict(coding=exp,direct_exp_gen=dict(exp_gen=exp))})
    isolate_workspaces(loop,0,"1_coding",dest)
    assert ws.workspace_path.is_relative_to(dest)
    ws.inject_files.assert_called_once()
    events=[]
    async def trial(number, packet):
        return "x",SimpleNamespace(decision=False)
    unexpected = Mock(side_effect=AssertionError("replayed completed stages"))
    asyncio.run(coordinate(first=1,last=1,previous={},investigate=unexpected,supplement=unexpected,
                           prepare=lambda:None,experiment=trial,observe=lambda n,node,*a: events.append(node),
                           resume_stage=True))
    assert events==["prepare","experiment","feedback"]
    (session/"2_running").write_bytes(b"result")
    assert not partial_checkpoint(source,meta)
