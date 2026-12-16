import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from quantumn.data.etf_research_facts import lookup
from quantumn.tools.market import query


class CapitalTest(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)/"qlib"
        (self.root/"calendars").mkdir(parents=True)
        self.calendar = self.root/"calendars/day_future.txt"
        self.calendar.write_text("2026-07-03\n2026-07-06\n")

    @patch("quantumn.data.fund_capital.requests.get")
    def test_all_funds_share_day_cache(self, get):
        response = get.return_value
        response.url = "https://query.sse.com.cn/"
        response.json.return_value = {"result":[
            dict(SEC_CODE="510300",STAT_DATE="2026-07-03",TOT_VOL="2411958.77"),
            dict(SEC_CODE="588170",STAT_DATE="2026-07-03",TOT_VOL="2078144.7")]}
        def one(code,refresh=False):
            return query(self.root,"shares",code,"2026-07-03","2026-07-03",refresh=refresh)
        self.assertEqual(one("SH510300")["rows"][0]["closing_shares"],24119587700)
        self.assertEqual(one("SH588170")["rows"][0]["closing_shares"],20781447000)
        get.assert_called_once()
        one("SH588170",True)
        self.assertEqual(get.call_count,2)
        r = query(self.root,"shares","SH588170","2026-07-03","2026-07-06")
        self.assertEqual(r["status"],"partial")
        self.assertEqual(r["missing_dates"],["2026-07-06"])
        with self.assertRaises(ValueError):
            query(self.root,"shares","SZ159915","2026-07-03","2026-07-03",source="sse")

    @patch("quantumn.data.fund_capital.requests.get")
    def test_no_imputed_flow_on_split(self,get):
        data = [dict(BZDM="588170",FSRQ="2026-07-03",QMZFE=20781447000,QJSG="",QJSH=""),
                dict(BZDM="588170",FSRQ="2026-09-30",QMZFE=46023447000,QJSG=155692000000,QJSH=129474000000)]
        get.return_value.content = ('var data={"data":'+json.dumps(data)+'};').encode()
        r = query(self.root,"flows","SH588170","2026-07-01","2026-09-30")
        self.assertEqual(r["status"],"partial")
        self.assertIsNone(r["rows"][0]["net_subscriptions"])
        self.assertEqual(r["rows"][1]["net_subscriptions"],26218000000)
        self.assertEqual(query(self.root,"flows","SH510300","2026-07-01","2026-09-30")["status"],"unavailable")

    @patch("quantumn.tools.market.fetch")
    def test_split_is_flagged_without_claiming_a_cause(self,fetch):
        fetch.return_value = [dict(date="2026-07-03",close=3.579),dict(date="2026-07-06",close=1.192)]
        r = query(self.root,"daily","SH588170","2026-07-03","2026-07-06")
        self.assertTrue(r["rows"][1]["basis_warning"])
        self.assertTrue(r["warnings"])

    @patch("quantumn.tools.market.fetch")
    def test_do_not_splice_adjusted_prices(self,fetch):
        fetch.side_effect=[[dict(date="2026-07-03",close=1)],[dict(date="2026-07-06",close=2)]]
        r = query(self.root,"qfq","SH588170","2026-07-03","2026-07-06")
        self.assertEqual(r["status"],"partial")
        self.assertEqual(r["count"],1)
        self.assertEqual(r["rows"][0]["adjustment"],"qfq")

    @patch("quantumn.data.fund_capital.daily_shares",return_value=([],{}))
    def test_analyst_cutoff(self,fetch):
        bundle=dict(ticker="588170",online_enabled=True,start="2026-07-03",as_of="2026-07-06T15:00:00+08:00")
        with patch("quantumn.data.etf_sessions.CALENDAR",self.calendar):
            lookup(bundle,"market","每日份额")
            self.assertEqual(fetch.call_args.args[-1],["2026-07-03"])
            lookup(dict(bundle,online_enabled=False),"market","每日份额")
            fetch.assert_called_once()
