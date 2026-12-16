from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from quantumn.data.etf_research import INDEX, SHANGHAI, evidence
from quantumn.data.etf_research_feeds import feed_result
from quantumn.data.etf_sessions import last_closed


class SessionDataTest(unittest.TestCase):
    def test_intraday_and_weekend_cutoff(self):
        with patch("quantumn.data.etf_sessions.CALENDAR") as calendar:
            calendar.read_text.return_value = "2026-12-11\n2026-12-14\n2026-12-15"
            for day, hour, expected in [(13, 18, "2026-12-11"), (14, 14, "2026-12-11"), (14, 15, "2026-12-14")]:
                self.assertEqual(last_closed(datetime(2026,12,day,hour,tzinfo=SHANGHAI)), expected)

    def test_reconstruction_respects_auction_and_nav_visibility(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "etf_market/closed.json"
            path.parent.mkdir()
            days = ["2026-12-11", "2026-12-14"]
            quote = dict(close=1.01, prior_close=1, amount_cny=100, source="交易所", obtained_at="2026-12-15T11:10:00+08:00")
            path.write_text(json.dumps(dict(sessions={d:{code:quote for code in INDEX} for d in days},
                nav={"588170":{d:dict(date=d, unit_nav=1) for d in days}},
                tracking_index={"588170":{d:dict(date=d, close=100) for d in days}})))
            for hour, expected in [(9, days[:1]), (16, days)]:
                bundle = evidence(root, "588170", days[0], datetime(2026,12,14,hour,tzinfo=SHANGHAI))
                for field in ("prices", "tracking_index"):
                    self.assertEqual([r["date"] for r in bundle[field]], expected)
                self.assertEqual([r["date"] for r in bundle["nav"]], days[:1])
                self.assertEqual(bundle["nav"][0]["premium_pct"], 1)

    def test_fund_history_keeps_all_dated_rows(self):
        rows = [dict(date=f"2026-07-{d:02d}", unit_nav=1) for d in range(1, 32)]
        result = feed_result(dict(ticker="588170", nav=rows, online={"eastmoney/nav/588170":rows[-2:]}),
                             {"feed":"funddata"})
        self.assertEqual(result["data"]["eastmoney/nav/588170"], rows)
