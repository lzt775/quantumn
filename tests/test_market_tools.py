import sys
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from quantumn.tools.market import normalize, query
from quantumn.runtime import interpreter


class MarketToolsTest(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/"qlib"
        self.root.mkdir()
        for folder in ("calendars", "instruments"):
            (self.root / folder).mkdir()
        for file in ("day", "day_future"):
            (self.root / "calendars" / (file+".txt")).write_text("2026-03-02\n2026-03-03\n")

    def test_exchange_is_explicit(self):
        self.assertEqual(normalize("000001.sz"), "SZ000001")
        self.assertNotEqual(normalize("SH000001"), normalize("SZ000001"))
        for code in ("000001", "../300", "000001.SZ.SH"):
            with self.assertRaises(ValueError):
                normalize(code)

    def test_environment(self):
        self.assertEqual(interpreter("other", "QUANTUMN_EMPTY_OVERRIDE"), sys.executable)

    def test_members(self):
        (self.root / "instruments/csi300.txt").write_text(
            "SH600000 2026-03-02 2026-03-02\nSZ000001 2026-03-03 2026-03-03\n")
        def day(d):
            return query(self.root, "members", "SH000300", d, d)
        self.assertEqual(day("2026-03-02")["rows"][0]["symbol"], "SH600000")
        self.assertEqual(day("2026-03-04")["status"], "outside_coverage")

    @patch("quantumn.tools.market.fetch")
    def test_fill_only_missing_days(self, fetch):
        fetch.side_effect = [[dict(date="2026-03-02",close=1)],
                             [dict(date="2026-03-02",close=3),dict(date="2026-03-03",close=2)],
                             [dict(date="2026-03-03",close=2)]]
        r = query(self.root,"daily","SZ000001","2026-03-02","2026-03-03")
        self.assertEqual([x["close"] for x in r["rows"]], [1,2])
        self.assertEqual(r["status"],"partial")
        self.assertEqual(r["price_conflicts"][0]["differences"]["close"], [1,3])
        self.assertEqual(r["compared_dates"],2)
        self.assertEqual(r["attempts"][1]["count"],1)

    @patch("quantumn.tools.market.fetch")
    def test_coverage_and_failures(self, fetch):
        fetch.return_value = [dict(date="2026-03-03")]
        self.assertEqual(query(self.root,"news","SH600519","2025-01-01","2025-12-31")["status"],"outside_coverage")
        fetch.side_effect = TimeoutError()
        self.assertEqual(query(self.root,"daily","SZ000001","2026-03-02","2026-03-03")["status"],"unavailable")

    def test_api(self):
        from fastapi.testclient import TestClient
        from quantumn.web.app import create_app
        with TestClient(create_app()) as client:
            self.assertIn("daily", {t["id"] for t in client.get("/api/tools").json()["tools"]})
            self.assertIn("daily", {t["id"] for t in client.get("/api/tools").json()["tools"]})
            self.assertEqual(client.get("/api/tools/daily?symbol=000001&start=2026-01-01&end=2026-01-02").status_code,422)
