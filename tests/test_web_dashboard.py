"""The dashboard reads saved experiments and validates work before queueing it."""

import csv
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from quantumn.web.app import create_app


class WebDashboardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temporary.name)
        (cls.root / "configs").mkdir()
        (cls.root / "outputs").mkdir()
        data = cls.root / "qlib_data" / "cn_data"
        (data / "calendars").mkdir(parents=True)
        (data / "instruments").mkdir()
        (data / "calendars" / "day.txt").write_text("2024-01-02\n2024-12-31\n", encoding="utf-8")
        (data / "instruments" / "csi300.txt").write_text(
            "SH600000\t2024-01-01\t2024-12-31\n", encoding="utf-8"
        )
        project = Path(__file__).resolve().parents[1]
        shutil.copy(project / "configs" / "research.toml", cls.root / "configs" / "research.toml")
        cls._make_artifacts()
        cls.client = TestClient(create_app(cls.root / "configs" / "research.toml"))

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    @classmethod
    def _make_artifacts(cls):
        comparison = cls.root / "outputs" / "comparison_fixture"
        comparison.mkdir()
        variants = []
        rows = []
        for name in ("momentum_20", "low_volatility_20"):
            run = cls.root / "outputs" / f"{name}_fixture"
            run.mkdir()
            config = {
                "name": name, "factor_name": name.rsplit("_", 1)[0], "lookback_days": 20,
                "start": "2024-01-01", "end": "2024-12-31", "evaluation_start": "2024-07-01",
                "universe": "csi300", "benchmark": "SH000300", "data_release": "fixture",
            }
            metrics = {
                "trading_days": 12, "total_return": 0.1, "benchmark_return": 0.05,
                "max_drawdown": -0.02, "total_turnover": 2.0, "total_cost": 100.0,
            }
            summary = {
                "config": config, "metadata": {"last_trade_date": "2024-01-17"},
                "periods": {period: metrics for period in ("all", "research", "evaluation")},
                "decision_count": 2, "filled_trade_count": 4,
                "data_health": {"warning_count": 1},
            }
            (run / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
            with (run / "daily.csv").open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(["datetime", "bench", "net_equity_index"])
                for day in range(2, 14):
                    writer.writerow([f"2024-01-{day:02d}", 0.001, 1 + day * 0.001])
            with (run / "trades.csv").open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(["trade_date", "symbol", "side"])
                for day in range(2, 6):
                    writer.writerow([f"2024-01-{day:02d}", "SH600000", "buy"])
            variants.append({"name": name, "output_dir": str(run), "config": config})
            for period in ("all", "research", "evaluation"):
                rows.append({"variant": name, "period": period, "net_return": .1,
                             "benchmark_return": .05, "excess_return": .05,
                             "max_drawdown": -.02, "turnover": 2, "cost_amount": 100,
                             "data_warnings": 1, "trading_days": 12})
        (comparison / "comparison.json").write_text(
            json.dumps({"run_at_utc": "2024-01-18T00:00:00Z", "variants": variants}), encoding="utf-8"
        )
        with (comparison / "comparison.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    def test_frontend_and_metadata_are_available(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("因子实验台", page.text)
        self.assertEqual(self.client.get("/assets/app.js").status_code, 200)
        meta = self.client.get("/api/meta").json()
        self.assertIn("momentum", {item["name"] for item in meta["factors"]})
        self.assertIn("low_volatility", {item["name"] for item in meta["factors"]})
        self.assertEqual(meta["data_max"], "2024-12-31")

    def test_existing_comparison_and_preview_pagination(self):
        comparisons = self.client.get("/api/comparisons").json()
        self.assertTrue(comparisons)
        comparison = self.client.get(f"/api/comparisons/{comparisons[0]['id']}")
        self.assertEqual(comparison.status_code, 200)
        payload = comparison.json()
        self.assertGreaterEqual(len(payload["runs"]), 2)
        self.assertGreater(len(payload["runs"][0]["series"]), 10)
        run_id = payload["runs"][0]["id"]
        preview = self.client.get(f"/api/runs/{run_id}/tables/trades?limit=2&offset=1").json()
        self.assertEqual(len(preview["rows"]), 2)
        self.assertGreater(preview["total"], 2)
        self.assertIn("side", preview["columns"])
        self.assertEqual(self.client.get(f"/api/runs/{run_id}/download/trades").status_code, 200)

    def test_invalid_paths_and_input_are_rejected(self):
        self.assertEqual(self.client.get("/api/runs/does_not_exist").status_code, 404)
        self.assertEqual(self.client.get("/api/comparisons/does_not_exist").status_code, 404)
        body = {
            "start": "2024-01-01", "end": "2024-12-31", "evaluation_start": "2024-07-01",
            "variants": [{"factor": "momentum", "window": 20}, {"factor": "momentum", "window": 20}],
        }
        self.assertEqual(self.client.post("/api/jobs", json=body).status_code, 400)
        body["variants"][1] = {"factor": "unknown", "window": 20}
        self.assertEqual(self.client.post("/api/jobs", json=body).status_code, 400)
        body["variants"][1] = {"factor": "low_volatility", "window": 20}
        body["end"] = "2027-01-01"
        self.assertEqual(self.client.post("/api/jobs", json=body).status_code, 400)


if __name__ == "__main__":
    unittest.main()
