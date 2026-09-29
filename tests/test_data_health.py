"""Data problems must be visible before a backtest is allowed to run."""

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from quantumn.data.health import inspect_execution_prices, inspect_market_data
from quantumn.factors.factory import make_factor


class DataHealthTest(unittest.TestCase):
    def setUp(self):
        self.calendar = pd.DatetimeIndex(["2024-01-02", "2024-01-03"])
        self.decisions = {self.calendar[0]: self.calendar[1]}
        index = pd.MultiIndex.from_product(
            [["SH1", "SH2"], self.calendar], names=["instrument", "datetime"]
        )
        self.features = pd.DataFrame(
            {"open": 10.0, "close": 10.0, "volume": 100.0,
             "lookback_close": 9.0, "score": 0.1}, index=index
        )
        self.benchmark = pd.Series([10.0, 11.0], index=self.calendar)

    def inspect(self, top_n=2):
        return inspect_market_data(
            self.calendar, self.decisions, self.features, self.benchmark,
            top_n=top_n, factor=make_factor("momentum", 20), benchmark_symbol="SH000300",
        )

    def test_missing_benchmark_day_stops_backtest_even_if_other_days_have_data(self):
        self.benchmark.iloc[1] = float("nan")
        report = self.inspect()
        self.assertTrue(report.has_errors)
        self.assertIn("invalid_benchmark_close", report.summary()["issue_counts"])

    def test_missing_history_reduces_valid_candidate_count(self):
        self.features.loc[("SH2", self.calendar[0]), "lookback_close"] = float("nan")
        report = self.inspect()
        self.assertTrue(report.has_errors)
        self.assertEqual(report.candidate_counts[0]["valid"], 1)
        self.assertIn("insufficient_history", report.summary()["issue_counts"])

    def test_cutoff_ties_are_visible_without_failing_valid_research(self):
        self.features["score"] = 0.0
        report = self.inspect(top_n=1)
        self.assertFalse(report.has_errors)
        self.assertEqual(report.candidate_counts[0]["zero_scores"], 2)
        self.assertEqual(report.candidate_counts[0]["cutoff_ties"], 2)
        self.assertIn("score_cutoff_tie", report.summary()["issue_counts"])

    def test_selected_execution_price_is_fatal_and_writes_diagnostics(self):
        self.features.loc[("SH1", self.calendar[1]), "open"] = float("nan")
        report = self.inspect()
        self.assertFalse(report.has_errors)  # An unrelated missing quote is only a warning.
        inspect_execution_prices(report, {self.calendar[1]: ["SH1"]}, self.features)
        self.assertTrue(report.has_errors)
        with tempfile.TemporaryDirectory() as directory:
            report.write(Path(directory))
            issues = pd.read_csv(Path(directory) / "data_health.csv")
            self.assertIn("invalid_execution_open", set(issues["code"]))
            self.assertIn("状态：未通过", (Path(directory) / "data_health.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
