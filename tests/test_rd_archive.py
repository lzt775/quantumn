import json
from types import SimpleNamespace as Obj

import pytest

from quantumn.rd_archive import evidence_status, export_round, holdout_summary, summary
from quantumn.rd_resume import carry_stage, isolate_workspaces, partial_checkpoint, STEPS
from quantumn.web.rd_timeline import timeline


def test_exited_runner_can_finish_freeze_without_adding_a_round(tmp_path):
    import os
    meta=dict(status="running",rounds=1,freeze_status="failed",training_effective={"trainer":"ridge"},
              research_rounds=[dict(round=1,proposal={"idea":"x"})])
    path=tmp_path/"trace/__session__/0/4_record"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"RDAGENT_SIGNED_PICKLE_V1\n"+b"x"*40)
    assert partial_checkpoint(tmp_path,meta) is None
    (tmp_path/"runner.json").write_text(json.dumps(dict(pid=os.getpid(),started=0)))
    assert partial_checkpoint(tmp_path,meta)==path
    t=timeline(tmp_path,dict(meta,status="failed"))
    assert t["stages"][-1]["state"]=="failed"
    assert t["last_saved"]["stage"]=="record"


@pytest.mark.parametrize("stage", STEPS[2:])
def test_late_checkpoint_reuses_only_completed_outputs(tmp_path,stage):
    old,new=tmp_path/"old",tmp_path/"new"
    path=old/"trace/__session__/0"/stage
    path.parent.mkdir(parents=True)
    path.write_bytes(b"RDAGENT_SIGNED_PICKLE_V1\n"+b"x"*40)
    meta=dict(status="failed", rounds=1, research_rounds=[dict(round=1,proposal={"idea":"x"})],
              training_effective={"trainer":"ridge"},training_requested={"sizing":"rd"})
    assert partial_checkpoint(old,meta) is None
    (old/"policies_1.json").write_text("[]")
    assert partial_checkpoint(old,meta)==path
    assert partial_checkpoint(old,dict(meta,status="running")) is None
    ws=old/"workspaces"/"saved"
    ws.mkdir(parents=True)
    (ws/"ledger.csv").write_text("complete")
    (old/"progress").mkdir()
    (old/"progress/0-running-metrics.json").write_text("{}")
    (old/"progress/0-feedback-review.json").write_text("{}")
    new.mkdir()
    carry_stage(old,new,path,meta,{})
    assert (new/"policies_1.json").is_file()
    assert (new/"progress/0-running-metrics.json").is_file()
    assert (new/"progress/0-feedback-review.json").is_file()==(stage!="2_running")
    exp=Obj(result={"gain_pp":1},experiment_workspace=Obj(workspace_path=ws))
    loop=Obj(trace=Obj(hist=[(exp,None)] if stage=="4_record" else []),
             step_idx={0:STEPS.index(stage)+1},loop_prev_out={0:{"running":exp}})
    isolate_workspaces(loop,0,stage,new,old)
    target=exp.experiment_workspace.workspace_path
    assert target.parent==new/"workspaces"
    assert (target/"ledger.csv").read_text()=="complete"
    (target/"ledger.csv").write_text("branch")
    assert (ws/"ledger.csv").read_text()=="complete"


def test_round_export_keeps_feedback_separate_from_holdout(tmp_path):
    exp=Obj(result={"gain_pp":1,"changed_days":5},hypothesis="x")
    fb=Obj(decision=True,reason="accepted",observations="o",hypothesis_evaluation="e",new_hypothesis="n")
    row=summary(exp,fb,1)
    meta=dict(question="q",periods={},training_effective={},research_rounds=[{"round":1}],
              experiments=[row], research_memory=[dict(round=1,tasks=[dict(name="a")])])
    export_round(tmp_path,meta,1)
    path=tmp_path/"reviews/1.json"
    before=json.loads(path.read_bytes())
    assert "frozen_evaluation" not in before
    meta["frozen_evaluation"]=dict(round=1,gain_pp=-1)
    export_round(tmp_path,meta,1)
    after=json.loads(path.read_bytes())
    assert after["experiment"]["feedback"]==before["experiment"]["feedback"]
    assert after["experiment"]["decision"]
    assert after["tasks"]==[dict(name="a")]
    assert evidence_status(holdout_summary(after["frozen_evaluation"]))=="扣费后落后基线"
    assert evidence_status({"changed_days":0,"gain_pp":0})=="成交与基线相同"
    assert "frozen_evaluation" not in meta["research_memory"][0]
