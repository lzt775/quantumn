from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock,patch

from quantumn.data.macro import fed_statement, yields
from quantumn.data.news_history import history
from quantumn.tools.market import query
from quantumn.auction_role_facts import role_facts
from scripts.rd_proposal_tools import query_tools,tool_catalog


def article(day, title):
    return {"date":day,"发布时间":day+" 10:30","新闻标题":title,"新闻链接":"https://example.org/"+title}


class HistoricalSources(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/"qlib"

    @patch("quantumn.data.news_history.page")
    def test_seek_cross_page_boundary(self, page):
        pages = {1:[article("2026-09-01","a")],2:[article("2026-08-31","b")],
                 3:[article("2026-08-21","c")],4:[article("2026-08-21","d"),article("2026-08-20","e")]}
        page.side_effect = lambda code,n:pages.get(n,[])
        rows=history("SH688019","2026-08-21","2026-08-21")
        self.assertEqual([r["新闻标题"] for r in rows if r["date"]=="2026-08-21"],["c","d"])

    @patch("quantumn.tools.market.fetch")
    def test_merge_preserves_sources(self, fetch):
        fetch.side_effect=[[article("2026-08-21","a")],
                           [article("2026-08-21","a"),article("2026-07-07","b")]]
        r=query(self.root,"news","SH688019","2026-07-07","2026-08-21")
        self.assertEqual([row["provider"] for row in r["rows"]],["sina","eastmoney"])
        self.assertEqual(len(r["attempts"]),2)

    @patch("quantumn.data.macro.requests.get")
    def test_release_time(self,get):
        get.return_value.content=b"For release at 2:00 p.m. EST raise the target range for the federal funds rate by 1/4 percentage point to 4 to 4-1/4 percent."
        row=fed_statement(date(2026,12,9))
        self.assertEqual(row["published"],"2026-12-10T03:00:00+08:00")
        self.assertIn("4-1/4 percent",row["detail"])
        get.return_value.content=b"Date,2 Yr,10 Yr\n12/09/2026,4.1,4.3\n"
        self.assertEqual(list(yields(2026))[0]["spread_bp"],20)

    def test_macro_cutoff(self):
        def get(end):
            return query_tools([dict(tool="macro_events")],tool_catalog("SH600519",["close"],["2026-11-01",end]),
                               provider=None,python=None,database=None,tickers=[])[0]
        self.assertEqual(get("2026-11-10")["result"]["matched"],0)
        row=get("2026-11-11")
        self.assertEqual(row["result"]["matched"],1)
        self.assertEqual(role_facts({"E":row})["E:event1"]["event_day"],"2026-11-11")

    @patch("quantumn.data.research_sources.subprocess.run")
    def test_missing_income_not_imputed(self,run):
        import json
        run.return_value=Mock(returncode=0,stdout=json.dumps([{"公告日期":"20261031","报告日":"20260930",
                                                              "营业收入":0,"净利润":1}]))
        response=query(self.root,"income","SH688012","2026-10-01","2026-10-31")
        self.assertEqual(response["status"],"partial")
        self.assertEqual(response["rows"][0]["缺失核心字段"],"归属于母公司所有者的净利润")
