import os
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from scripts.rd_trading_team import evidence_digest, trading_team
from scripts.rd_proposal_tools import collect_evidence, usable_receipt
from quantumn.orchestration.delegation import analyst_spec, delegate
from test_etf_research import ModelEndpoint


class DelegationTest(TestCase):
    def setUp(self):
        self.brief = dict(question="比较股票池", market="csi300", cutoff="2025-11-03T15:00:00+08:00",
                          train=["2025-01-01","2025-11-03"], funds=[], observations=[],
                          tools={"research_universe":{"description":"核对成分"}, "ask_analyst":analyst_spec([])})
        self.record = dict(trading_queries=[])
        self.query = dict(tool="ask_analyst", arguments=dict(role="index",question="核实样本范围"))

    def test_targeted_trading_graph(self):
        server = ThreadingHTTPServer(("127.0.0.1",0),ModelEndpoint)
        server.calls, server.options, server.exercise_leak = [], [], False
        server.analyst_answer = "样本仅包含单只证券，无法据此推断全部指数成分股的表现。"
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        env = dict(ETF_LLM_MODEL="fixture", ETF_LLM_BASE_URL=f"http://127.0.0.1:{server.server_port}/v1",
                   ETF_LLM_API_KEY="", ETF_LLM_MAX_TOKENS="8192", ETF_LLM_THINKING="disabled")
        def run(request,execute,observe):
            self.assertNotIn("ask_analyst",request["tools"])
            with patch.dict(os.environ,env):
                reply = trading_team(sys.executable,Path(__file__).resolve().parents[1]/"engines/trading",
                                     {},request,execute,observe)
            self.assertEqual(reply["expected_roles"],["index"])
            return reply

        calls = []
        def lookup(batch):
            calls.extend(batch)
            return [dict(request=q,result=dict(symbols=["SH600519"],matched=1)) for q in batch]

        for _ in range(2):
            answer = delegate(self.query,self.brief,self.record,run,lookup,evidence_digest,lambda:None)
            self.assertIn("样本仅包含",answer["report"])
            self.assertFalse(usable_receipt(dict(request=self.query,result=answer)))
        self.assertEqual(len(calls),1)
        self.assertTrue(self.record["delegations"][1]["queries"][0]["reused"])
        self.assertEqual(len(self.brief["observations"]),1)
        self.assertIn("核实样本范围",str(server.calls))

    def test_new_receipt_can_end_search(self):
        def choose(context):
            if not context["observations"]:
                return '{"queries":[{"tool":"ask_analyst","arguments":{"role":"index","question":"成分"}}]}'
            return '{"queries":[],"evidence_ids":["E-abc"],"reason":"已核对"}'
        def execute(batch):
            self.brief["observations"].append(dict(request={"tool":"research_universe"},
                result={"matched":1},evidence_id="E-abc"))
            return [dict(request=batch[0],result=dict(kind="analyst_opinion",report="见回执"))]
        log = {}
        collect_evidence(self.brief,choose,execute,search_log=log)
        self.assertEqual(log["relied_on"],["E-abc"])

    def test_only_scoped_receipts_and_no_synthetic_opinion(self):
        self.record["rd_queries"] = [dict(request={"tool":"research_universe"},result={"matched":2})]
        args = self.query["arguments"]
        def run(request,execute,observe):
            self.assertIn("RD-1",request["question"])
            return dict(reports={"index":"工具事实"},role_deliveries={"index":{"status":"facts_only"}})
        def ask():
            return delegate(self.query,self.brief,self.record,run,None,evidence_digest,lambda:None)
        args["evidence_ids"] = ["RD-99"]
        self.assertIn("gap",ask())
        self.assertNotIn("delegations",self.record)
        args["evidence_ids"] = ["RD-1"]
        self.assertEqual(ask()["status"],"facts_only")
