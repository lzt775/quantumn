from pathlib import Path
import json
import os
import subprocess
import sys

from quantumn.web.rd_progress import snapshot
from scripts.rd_trading_team import record_team_event
from quantumn.web.rd import persist_stop, describe


def test_stopped_record_agrees_with_dashboard(tmp_path):
    path = tmp_path / "run.json"
    path.write_text(json.dumps(dict(status="running", stage="coding", trace_id="trace")))
    persist_stop(tmp_path)
    persist_stop(tmp_path)
    assert json.loads(path.read_text(encoding="utf-8"))["status"] == "cancelled"
    row = describe(tmp_path, "fin_quant", detail=True)
    assert (row["status"], row["last_recorded_stage"]) == ("cancelled", "coding")


def test_parallel_role_completion():
    record = {"trading_team":{"reports":{}}}
    for role in ("index","sector"):
        record_team_event(record, dict(type="role",role=role))
    assert record["trading_team"]["active_roles"] == ["index","sector"]
    record_team_event(record, dict(type="report",role="index",text="completed"))
    assert record["trading_team"]["active_roles"] == ["sector"]
    assert record["trading_team"]["active_role"] == "sector"


def test_factor_events(tmp_path):
    destination = tmp_path / "factor_events" / "2"
    destination.mkdir(parents=True)
    (destination/"step.tmp").write_text("incomplete")
    (destination/"step.json").write_text(json.dumps({"name":"volume", "at":"14:08", "phase":"execute"}))
    assert snapshot(tmp_path)["factors"] == [dict(round=2,name="volume",at="14:08",phase="execute")]


def test_rd_pool(tmp_path):
    root = Path(__file__).resolve().parents[1]
    script = tmp_path / "probe.py"
    script.write_text("""
from pathlib import Path
import os,time
class Workspace:
    def execute(self):
        import pandas as pd
        return "OK", pd.DataFrame({"sample":[1.,2.,None]})
class Validator:
    def evaluate(self,**kwargs):
        return "values match", True
def code(task):
    base=Path(os.environ["QUANTUMN_FACTOR_EVENTS"])
    (base/task.factor_name).touch()
    deadline=time.monotonic()+30
    while not all((base/n).exists() for n in ('a','b')):
        if time.monotonic()>deadline: raise TimeoutError('workers never overlapped')
        time.sleep(.05)
    return task.factor_name
if __name__ == "__main__":
    from rdagent.components.coder.CoSTEER.task_progress import factor_batch
    from rdagent.components.coder.factor_coder.factor import FactorTask
    from rdagent.components.coder.factor_coder.evaluators import FactorEvaluatorForCoder
    tasks=[(code,(FactorTask(k, "test", "close"),)) for k in ('a','b')]
    assert factor_batch(tasks,n=1,phase='implement')==['a','b']
    evaluator=FactorEvaluatorForCoder(None)
    evaluator.value_evaluator=Validator()
    evaluations=[(evaluator.evaluate,(args[0],Workspace(),None,None)) for _,args in tasks]
    assert all(x.final_decision for x in factor_batch(evaluations,n=1,phase='evaluate'))
""")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(root/"engines/rd"),str(root/"src")]),
               QUANTUMN_FACTOR_EVENTS=str(tmp_path/"factor_events"/"1"), QUANTUMN_FACTOR_WORKERS="2",
               LITELLM_LOCAL_MODEL_COST_MAP="True")
    subprocess.run([sys.executable,str(script)],cwd=tmp_path,env=env,check=True,timeout=90)
    results = snapshot(tmp_path)["factors"]
    assert len({r["pid"] for r in results if r["phase"]=="implement"})==2
    assert [r["valid"] for r in results if "valid" in r]==[2,2]
    assert {r["name"] for r in results if r["phase"]=="evaluate" and r["status"]=="done"}=={"a","b"}
