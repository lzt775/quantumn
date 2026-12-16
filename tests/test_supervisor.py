from unittest import TestCase
from langchain_core.messages import AIMessage
from test_investigator import OfflineModel
from quantumn.orchestration.supervisor import supervise
from quantumn.orchestration.registry import analysts
from quantumn.orchestration.router import plan, Request
from scripts.rd_proposal_tools import planner_prompt, prompt_evidence, usable_receipt, query_tools


class SupervisorTest(TestCase):
    def test_web_planner_reaches_rd_command(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from fastapi.testclient import TestClient
        from quantumn.web.app import create_app
        app = create_app()
        jobs = app.state.jobs
        with TestClient(app) as client, patch.object(jobs,"submit_task",return_value={"id":"fixture"}) as submit, \
                patch.object(jobs,"run_process",return_value=SimpleNamespace(returncode=0)) as process:
            body = dict(mode="experiment",question="研究588170高开因子",planner="deepagents",
                        start="2026-01-01",end="2026-12-14")
            self.assertEqual(client.post("/api/research/plan", json=body).json()["planner"],"deepagents")
            res = client.post("/api/research/jobs",json=body)
            self.assertEqual(res.status_code,202,res.text)
            submit.call_args.args[0]("fixture")
            cmd = process.call_args.args[1]
            self.assertEqual(cmd[cmd.index("--planner")+1],"deepagents")
            self.assertIn("--opening-gap",cmd)

    def test_delegate_without_fact_is_not_evidence(self):
        record = dict(trading_queries=[],rd_queries=[],rd_search={})
        brief = dict(tools={"ask_analyst":{}},question="检查反例",observations=[])
        model = OfflineModel(responses=[
            AIMessage(content="",tool_calls=[dict(name="check",id="a",
                args=dict(tool="ask_analyst",arguments=dict(role="index",question="样本覆盖如何？")))]),
            AIMessage(content="",tool_calls=[dict(name="cite",id="b",
                args=dict(evidence_ids=["RD-1"],reason="引用分析师"))]),
            AIMessage(content="限于现有样本")])
        def execute(batch):
            return [dict(request=batch[0],result=dict(kind="analyst_opinion",report="样本不足"))]
        result = supervise(brief,record,execute,lambda:None,prompt=planner_prompt,digest=prompt_evidence,
                           usable=usable_receipt,model_factory=lambda _:model)
        self.assertIn("未登记有效原始回执",result)
        self.assertEqual(record["rd_search"]["actions"][0]["action"],"delegate")
        self.assertEqual(record["rd_search"]["evidence_status"],"uncited")

    def test_roles_and_planner_selection(self):
        self.assertEqual(len(analysts(True,False)),3)
        self.assertEqual(len(analysts(True)),7)
        self.assertNotIn("etf_analyst_v2", analysts(False))
        req = Request(question="研究588170高开因子",start="2026-01-01",end="2026-12-14",planner="deepagents")
        self.assertEqual(plan(req)["planner"],"deepagents")
        self.assertEqual(plan(req)["engine"],"rd")

    def test_trading_cache_and_scoped_followup(self):
        original = dict(request=dict(tool="training_bars",arguments={"fields":["close"]}),
                        result=dict(matched=5),evidence_id="E-a")
        record = dict(trading_queries=[original],rd_queries=[],rd_search={})
        catalog = {"training_bars":{"fields":["close"],"window":["2025-01-01","2025-05-01"],"symbol":"SH600519"},
                   "read_evidence":{}}
        brief = dict(tools=catalog,question="核对训练数据",train=catalog["training_bars"]["window"],
                     observations=prompt_evidence([original]))
        def check(idx,**args):
            return AIMessage(content="",tool_calls=[dict(name="check",args=args,id=str(idx))])
        model = OfflineModel(responses=[
            check(1,**original["request"]),
            check(2,tool="daily",arguments={}),
            check(3,tool="training_bars",arguments=dict(fields=["close"],end="2025-06-01")),
            check(4,tool="read_evidence",arguments={"evidence_id":"E-a"}),
            AIMessage(content="",tool_calls=[dict(name="cite",id="5",args={"evidence_ids":["RD-1"],"reason":"无效"})]),
            AIMessage(content="",tool_calls=[dict(name="cite",id="6",args={"evidence_ids":["E-a"],"reason":"已核对"})]),
            AIMessage(content="仅依据训练窗口")])
        def execute(batch):
            return query_tools(batch,catalog,provider=None,python=None,database=None,tickers=[],round_record=record)
        result = supervise(brief,record,execute,lambda:None,prompt=planner_prompt,digest=prompt_evidence,
                           usable=usable_receipt,model_factory=lambda _:model)
        self.assertEqual(result,"仅依据训练窗口")
        self.assertEqual(len(record["rd_queries"]),2)
        self.assertEqual(record["rd_queries"][0]["result"]["status"],"invalid_parameters")
        self.assertIn("receipt_page",record["rd_queries"][1]["result"])
        self.assertEqual(record["rd_search"]["relied_on"],["E-a"])
        self.assertEqual(record["rd_search"]["actions"][0]["action"],"reuse")
