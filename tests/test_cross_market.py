import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from quantumn.tools.market import query
from quantumn.orchestration.router import Request,plan


class CrossMarketTest(TestCase):
    @patch("quantumn.orchestration.graph.query")
    def test_fund_to_business(self,fetch):
        from quantumn.orchestration.graph import execute
        req = Request(question="查588170持仓行业和主营构成",start="2025-10-01",end="2026-12-15",
                      depth=1,mode="data")
        def lookup(root,tool,symbol,start,end):
            rows = [{"date":"2026-06-30","股票代码":"600519","占净值比例":20},
                    {"date":"2026-09-30","股票代码":"688120","占净值比例":9},
                    {"date":"2026-09-30","股票代码":"688012","占净值比例":5}] if tool=="holdings" else []
            return dict(tool=tool,symbol=symbol,rows=rows)
        fetch.side_effect=lookup
        state=execute(self.root,req,plan(req),None,lambda _:None)
        self.assertEqual([(p["tool"],p["symbol"]) for p in state["evidence"]],
                         [("holdings","SH588170"),("industry","SH688120"),("business","SH688120")])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/"qlib"

    def test_route(self):
        def route(text):
            return plan(Request(question=text,start="2026-01-01",end="2026-11-30"))
        self.assertEqual(route("中国 CPI PPI PMI")["tools"],["cn_cpi","cn_ppi","cn_pmi"])
        self.assertEqual(route("US.NVDA走势")["symbol"],"NVDA")
        self.assertEqual(route("中微公司 SH688012 行业和主营构成")["tools"],["industry","business"])
        with self.assertRaises(ValueError):
            route("US.NVDA 因子回测")

    @patch("quantumn.tools.market.fetch")
    def test_industry_date_and_standard(self, fetch):
        fetch.return_value=[{"date":d,"分类标准编码":s,"行业编码":i} for d,s,i in [
            ("2021-01-01","A","1"),("2024-01-01","A","2"),("2022-01-01","B","3")]]
        def lookup(day):
            return query(self.root,"industry","SH600519",day,day)
        self.assertEqual([r["行业编码"] for r in lookup("2023-12-31")["rows"]],["1","3"])
        self.assertEqual(lookup("2025-01-01")["rows"][-1]["行业编码"],"2")
        fetch.assert_called_once()

    @patch("quantumn.tools.market.fetch")
    def test_sibling_data_roots_never_reuse_one_anothers_results(self,fetch):
        fetch.return_value=[dict(date="2026-03-30",close=1)]
        query(self.root,"us_daily","NVDA","2026-01-01","2026-12-15")
        fetch.side_effect=TimeoutError()
        other=query(self.root.parent/"another","us_daily","NVDA","2026-01-01","2026-12-15")
        self.assertEqual(other["status"],"unavailable")

    @patch("quantumn.tools.market.fetch")
    def test_cache_refresh_and_expired_source_failure(self,fetch):
        def read(refresh=False):
            return query(self.root,"us_daily","NVDA","2026-01-01","2026-12-15",refresh=refresh)
        fetch.return_value=[dict(date="2026-03-30",close=1)]
        self.assertEqual(read()["attempts"][0]["cache"],"live")
        self.assertEqual(read()["attempts"][0]["cache"],"hit")
        fetch.return_value=[dict(date="2026-03-30",close=2)]
        self.assertEqual(read(True)["rows"][0]["close"],2)
        with closing(sqlite3.connect(self.root.parent/"market_cache/sources.sqlite3")) as db, db:
            db.execute("UPDATE snapshots SET fetched='2020-01-01T00:00:00+08:00'")
        fetch.side_effect=TimeoutError()
        result=read()
        self.assertEqual(result["status"],"partial")
        self.assertEqual(result["attempts"][0]["cache"],"stale")
        self.assertEqual(read(True)["status"],"unavailable")

    @patch("quantumn.data.macro.requests.get")
    def test_month_is_not_publication_time(self,get):
        get.return_value.json.return_value={"result":{"data":[
            {"REPORT_DATE":"2024-02-01 00:00:00","NATIONAL_SAME":0,"NATIONAL_SEQUENTIAL":-0.1}]}}
        r=query(self.root,"cn_cpi","SH000300","2024-02-01","2024-02-29")
        self.assertEqual(r["rows"][0]["date"],"2024-02-29")
        self.assertEqual(r["rows"][0]["cpi_yoy_pct"],0)
        self.assertIsNone(r["rows"][0]["published"])
