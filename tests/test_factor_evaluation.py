"""Timing, missing-label, tie, and aggregation contracts for factor diagnostics."""

from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from qlib_fixture import write_qlib_dataset
from quantumn.data.forward_returns import EvaluationQuotes, build_forward_returns, read_evaluation_quotes
from quantumn.factors.evaluation import evaluate_factor, summarize_evaluation


class ForwardReturnTest(unittest.TestCase):
    def setUp(self):
        self.calendar = pd.bdate_range("2024-01-02", periods=8)
        self.bars = pd.DataFrame({
            "open": [10., 20., 24., 30., 32., 36., 40., 44.],
            "close": [11., 21., 25., 31., 33., 37., 41., 45.], "volume": 100.,
        }, index=self.calendar)
        self.prices = pd.concat({"SH1": self.bars}, names=["instrument", "datetime"])
        self.scores = pd.Series([0.5], index=pd.MultiIndex.from_tuples(
            [("SH1", self.calendar[0])], names=["instrument", "datetime"]))

    def test_next_open_entry_and_trading_day_exit_with_real_qlib_reader(self):
        with tempfile.TemporaryDirectory() as directory:
            write_qlib_dataset(Path(directory), self.calendar, {"SH1": self.bars})
            quotes = read_evaluation_quotes(Path(directory), ["SH1"], "2024-01-02", "2024-01-11")
            labels = build_forward_returns(self.scores, quotes, [1, 5]).set_index("horizon")
        self.assertEqual(labels.loc[1, "entry_date"], self.calendar[1])
        self.assertEqual(labels.loc[1, "exit_date"], self.calendar[2])
        self.assertAlmostEqual(labels.loc[1, "forward_return"], 24 / 20 - 1)
        self.assertAlmostEqual(labels.loc[5, "forward_return"], 40 / 20 - 1)

    def test_gaps_invalid_quotes_and_tail_are_not_forward_filled(self):
        for field, value in (("open", np.nan), ("volume", 0.), ("close", np.inf)):
            with self.subTest(field=field):
                prices = self.prices.copy()
                prices.loc[("SH1", self.calendar[3]), field] = value
                quotes = EvaluationQuotes(self.calendar, prices, "test")
                labels = build_forward_returns(self.scores, quotes, [1, 5, 7]).set_index("horizon")
                self.assertEqual(labels.loc[1, "label_status"], "valid")
                self.assertEqual(labels.loc[5, "label_status"], "incomplete_future_quotes")
                self.assertTrue(pd.isna(labels.loc[5, "forward_return"]))
                self.assertEqual(labels.loc[7, "label_status"], "insufficient_future_calendar")
        missing = self.prices.drop(("SH1", self.calendar[3]))
        labels = build_forward_returns(self.scores, EvaluationQuotes(self.calendar, missing, "test"), [5])
        self.assertTrue(pd.isna(labels.iloc[0].forward_return))
        with self.assertRaises(ValueError):
            build_forward_returns(pd.concat([self.scores, self.scores]),
                                  EvaluationQuotes(self.calendar, self.prices, "test"), [1])


def observations(date="2024-01-02", horizon=5, count=10):
    return pd.DataFrame({
        "symbol": [f"SH{i}" for i in range(count)], "decision_date": pd.Timestamp(date),
        "horizon": horizon, "score": np.arange(count, dtype=float),
        "entry_date": pd.Timestamp(date) + pd.Timedelta(days=1),
        "exit_date": pd.Timestamp(date) + pd.Timedelta(days=horizon + 1),
        "forward_return": np.arange(count, dtype=float) / 100,
        "label_status": "valid",
    })


class FactorEvaluationTest(unittest.TestCase):
    def test_direction_and_groups_match_known_positive_and_negative_relationships(self):
        for direction in (1, -1):
            with self.subTest(direction=direction):
                labels = observations()
                labels["forward_return"] *= direction
                # Row index labels are not observation keys; callers may have
                # concatenated date frames without rebuilding their index.
                labels.index = [0] * len(labels)
                result = evaluate_factor(labels, min_pairs=2)
                self.assertAlmostEqual(result.by_date.iloc[0].rank_ic, direction)
                self.assertAlmostEqual(result.by_date.iloc[0].high_minus_low, direction * .08)
                self.assertEqual(result.groups["count"].tolist(), [2] * 5)

    def test_ties_are_not_split_and_constant_score_has_no_correlation(self):
        labels = observations()
        labels["score"] = 0.
        result = evaluate_factor(labels, min_pairs=2)
        self.assertEqual(result.observations["group"].unique().tolist(), [3])
        self.assertTrue(pd.isna(result.by_date.iloc[0].rank_ic))
        self.assertTrue(pd.isna(result.by_date.iloc[0].high_minus_low))

    def test_missing_future_label_does_not_change_signal_date_group(self):
        labels = observations()
        original = evaluate_factor(labels, min_pairs=2)
        labels.loc[0, "forward_return"] = np.nan
        labels.loc[0, "label_status"] = "incomplete_future_quotes"
        result = evaluate_factor(labels, min_pairs=2)
        pd.testing.assert_series_equal(original.observations["group"], result.observations["group"])
        self.assertEqual(result.by_date.iloc[0].paired_count, 9)
        self.assertEqual(result.by_date.iloc[0].missing_labels, 1)
        self.assertEqual(result.groups.iloc[0]["count"], 1)

    def test_period_straddles_and_equal_date_weighting(self):
        first = observations("2024-01-02", count=10)
        second = observations("2024-01-15", count=20)
        second["forward_return"] = -second["score"] / 100
        crossing = observations("2024-06-26")
        last = observations("2024-07-02")
        result = evaluate_factor(pd.concat([first, second, crossing, last], ignore_index=True), min_pairs=2)
        summary = summarize_evaluation(result, pd.Timestamp("2024-07-01")).set_index("period")
        self.assertEqual(summary.loc["all", "decision_dates"], 4)
        self.assertEqual(summary.loc["research", "decision_dates"], 2)
        self.assertEqual(summary.loc["evaluation", "decision_dates"], 1)
        self.assertAlmostEqual(summary.loc["research", "mean_rank_ic"], 0.)


if __name__ == "__main__":
    unittest.main()
