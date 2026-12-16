from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, Mock

from quantumn.data.intraday import TIMES, historical
from quantumn.data.etf_sessions import SHANGHAI
from quantumn.tools.market import query


class IntradayTest(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)/"qlib"
        (self.root/"calendars").mkdir(parents=True)
        self.days = ["2026-07-03","2026-07-06"]
        (self.root/"calendars/day_future.txt").write_text("\n".join(self.days))

    @patch("quantumn.data.fund_capital.shenzhen_file")
    def test_szse_cache_uses_units(self, fetch):
        fetch.return_value = ({d:{"159915":123456,"159919":999} for d in self.days},"url")
        for symbol,value in (("SZ159915",123456),("SZ159919",999)):
            rows = query(self.root,"shares",symbol,*self.days)["rows"]
            self.assertEqual([r["closing_shares"] for r in rows],[value,value])
        fetch.assert_called_once()

    @patch("quantumn.tools.market.fetch")
    def test_premium_no_forward_fill(self,fetch):
        fetch.side_effect=[[dict(date=d,close=1.01) for d in self.days]]*2+[[dict(date=self.days[0],unit_nav=1)]]
        r = query(self.root,"premium","SZ159915",*self.days)
        self.assertEqual(r["missing_nav"],self.days[1:])
        self.assertEqual(r["status"],"partial")
        self.assertEqual([p["premium_pct"] for p in r["rows"]],[1])

    @patch("quantumn.tools.market.fetch")
    def test_minute_fallback_by_session(self,fetch):
        def bars(day,price):
            return [dict(date=day,time=t,open=price,high=price,low=price,close=price,volume=1) for t in sorted(TIMES)]
        d,e = self.days
        fetch.side_effect=[bars(d,3)+bars(e,1)[:2],bars(d,2)+bars(e,2)[:-1],
                           [dict(date=d,close=3.001),dict(date=e,close=2)],
                           [dict(date=d,close=3.001),dict(date=e,close=2)]]
        r=query(self.root,"minutes","SH510300",d,e)
        self.assertEqual(r["count"],95)
        self.assertEqual(r["missing_bars"],{e:["15:00:00"]})
        self.assertEqual(r["rows"][0]["provider"],"wscn")
        self.assertEqual(r["rows"][-1]["provider"],"sina")
        self.assertEqual(r["close_discrepancies"][d]["difference"],-0.001)
        self.assertEqual(r["rows"][47]["close"],3)

    @patch("quantumn.data.intraday.requests.Session")
    def test_reordered_fields_and_timestamp(self,session):
        response = Mock()
        t = int(datetime(2026,7,3,9,35,tzinfo=SHANGHAI).timestamp())
        response.json.return_value = {"data":{"fields":["open_px","low_px","high_px","close_px","turnover_volume","tick_at"],
            "candle":{"159915.SZ":{"lines":[[1,1,3,2,12,t],[1,1,1,1,1,t-86400]]}}}}
        session.return_value.__enter__.return_value.get.return_value=response
        rows=historical("SZ159915",self.days[0],self.days[0])
        self.assertEqual([(r["time"],r["close"]) for r in rows],[("09:35:00",2)])
