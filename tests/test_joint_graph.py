from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from unittest import TestCase

from quantumn.orchestration.joint import coordinate


class RouteTest(TestCase):
    def test_model_jobs_reuse_existing_runners(self):
        from fastapi.testclient import TestClient
        from quantumn.web.app import create_app
        app = create_app()
        with TestClient(app) as client, patch.object(app.state.jobs, "submit_task", return_value={"id":"fixture"}) as submit:
            for question, expected in [("分析588170走势","trading"), ("研究588170高开因子","rd"),
                                       ("SH600519模型训练","rd")]:
                req = dict(question=question,start="2026-01-01",end="2026-11-10")
                preview = client.post("/api/research/plan",json=req).json()
                self.assertEqual(preview["engine"],expected)
                submit.assert_not_called()
                response = client.post("/api/research/jobs",json=req)
                self.assertEqual(response.status_code,202,response.text)
                self.assertEqual(response.json()["id"],"fixture")
                submit.assert_called_once()
                submit.reset_mock()

    def test_follow_latest_holdings(self):
        from quantumn.orchestration.router import Request, plan
        from quantumn.orchestration.graph import execute
        req = Request(question="查510300持仓新闻",start="2026-01-01",end="2026-12-01")
        with patch("quantumn.orchestration.graph.query") as fetch:
            fetch.side_effect = [
                dict(tool="holdings",symbol="SH510300",rows=[
                    {"date":"2026-03-31","股票代码":"600000"},{"date":"2026-06-30","股票代码":"000001"}]),
                dict(tool="news",symbol="SZ000001",rows=[])]
            result = execute(None,req,plan(req),None,lambda label: None)
            self.assertEqual(fetch.call_args.args[2],"SZ000001")
            self.assertEqual(len(result["evidence"]),2)


class JointGraphTest(IsolatedAsyncioTestCase):
    async def test_feedback_and_resume(self):
        events, inputs, setups = [], [], []

        def trading(n, hypothesis, feedback):
            inputs.append((n, hypothesis, feedback["reason"]))
            return {"proposal": str(n)}

        async def experiment(n, packet):
            self.assertEqual(packet, f"evidence-{n}")
            return f"H{n}", SimpleNamespace(decision=False, reason=f"R{n}")

        result = await coordinate(first=2, last=3, previous={"hypothesis":"H1","feedback":{"reason":"R1"}},
            investigate=trading, supplement=lambda brief: "evidence-"+brief["proposal"],
            prepare=lambda: setups.append(True), experiment=experiment,
            observe=lambda n, name, *rest: events.append(name))
        self.assertEqual(inputs, [(2,"H1","R1"), (3,"H2","R2")])
        self.assertEqual(setups, [True])
        self.assertEqual(events, ["trading","rd_research","prepare","experiment","feedback",
                                  "trading","rd_research","experiment","feedback"])
        self.assertEqual(result["feedback"]["reason"], "R3")
