from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from langchain_core.messages import AIMessage
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from quantumn.orchestration.investigator import Workspace, run
from quantumn.orchestration.router import Request


class OfflineModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


class ResearchTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.req = Request(question="查510300持仓新闻",mode="deep_research",tools=["holdings","news"],
                           start="2026-01-01",end="2026-12-14")
        (self.folder/"request.json").write_text(self.req.model_dump_json(),encoding="utf8")

    @patch("quantumn.orchestration.investigator.query")
    def test_scope(self,fetch):
        fetch.return_value = dict(tool="holdings",symbol="SH510300",rows=[{"股票代码":"600519"}])
        ws = Workspace(self.folder,None,self.req)
        self.assertIn("error",ws.investigate("news","SH600519"))
        self.assertIn("error",ws.investigate("minutes"))
        receipt = ws.investigate("holdings")["receipt"]
        rebuilt = Workspace(self.folder,None,self.req)
        self.assertEqual(rebuilt.investigate("holdings")["receipt"],receipt)
        fetch.assert_called_once()
        self.assertIn("SH600519",rebuilt.allowed)

    @patch("quantumn.orchestration.investigator.query")
    def test_native_agent(self,fetch):
        fetch.return_value = dict(tool="holdings",symbol="SH510300",rows=[{"股票代码":"600519"}])
        def tool(name,**args):
            return AIMessage(content="",tool_calls=[dict(id=name,name=name,args=args)])
        model = OfflineModel(responses=[
            tool("write_todos",todos=[dict(content="查持仓",status="in_progress")]),
            tool("investigate",tool="holdings"),
            AIMessage(content="完成核对")])
        result = run(self.folder,None,lambda _:model)
        self.assertEqual(result["report"],"完成核对")
        self.assertEqual(len(result["receipts"]),1)
        self.assertEqual(result["todos"][0]["content"],"查持仓")
        self.assertEqual(run(self.folder,None,lambda _:model),result)
        fetch.assert_called_once()

    def test_pause_and_resume(self):
        model = OfflineModel(responses=[AIMessage(content="已继续")])
        marker = self.folder/"pause"
        marker.touch()
        first = run(self.folder,None,lambda _:model)
        self.assertTrue(first["paused"])
        marker.unlink()
        final = run(self.folder,None,lambda _:model)
        self.assertEqual(final["report"],"已继续")

    @patch("quantumn.orchestration.investigator.query")
    def test_delegate(self,fetch):
        fetch.return_value = dict(tool="holdings",symbol="SH510300",rows=[{"股票代码":"600519"}])
        planner = OfflineModel(responses=[
            AIMessage(content="",tool_calls=[dict(id="a",name="task",args={
                "description":"核对基金持仓","subagent_type":"filings"})]),
            AIMessage(content="核对结束")])
        analyst = OfflineModel(responses=[
            AIMessage(content="",tool_calls=[dict(id="b",name="investigate",args={"tool":"holdings"})]),
            AIMessage(content="核对了持仓")])
        result = run(self.folder,None,lambda role:planner if role=="planner" else analyst)
        self.assertEqual(result["report"],"核对结束")
        fetch.assert_called_once()

    @patch("quantumn.orchestration.investigator.query")
    def test_concurrent_shared_receipt(self,fetch):
        from concurrent.futures import ThreadPoolExecutor
        fetch.return_value = dict(tool="holdings",symbol="SH510300",rows=[{"股票代码":"600519"}])
        ws = Workspace(self.folder,None,self.req)
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(ws.investigate,["holdings","holdings"]))
        self.assertEqual(results[0]["receipt"],results[1]["receipt"])
        fetch.assert_called_once()
        self.assertIn("error",ws.investigate("news","bad-code"))
