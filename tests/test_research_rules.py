"""Checks for timing, target construction, and report arithmetic."""

import unittest

import pandas as pd

from quantumn.backtest.report import calculate_metrics
from quantumn.portfolio.weights import make_target, ranked_equal_weights
from quantumn.risk.checks import validate_target
from quantumn.strategies.rebalance import monthly_decisions


class ResearchRulesTest(unittest.TestCase):
    def test_month_end_signal_executes_next_trading_day(self):
        dates = pd.DatetimeIndex(["2024-01-30", "2024-01-31", "2024-02-01", "2024-02-02"])
        self.assertEqual(monthly_decisions(dates), {dates[0]: dates[1], dates[1]: dates[2]})

    def test_ranking_ignores_missing_values_and_breaks_ties_by_symbol(self):
        scores = pd.Series({"SH2": 0.4, "SH1": 0.4, "SH3": float("nan"), "SH4": pd.NA})
        self.assertEqual(ranked_equal_weights(scores, 2), {"SH1": 0.5, "SH2": 0.5})

    def test_target_keeps_cash_and_rejects_overweight(self):
        target = make_target(
            pd.Timestamp("2024-01-31"), pd.Timestamp("2024-02-01"),
            pd.Series({"SH1": 0.2, "SH2": 0.1}), 2, 0.8,
        )
        self.assertAlmostEqual(target.cash_weight, 0.2)
        validate_target(target, 0.4, 2)
        with self.assertRaises(ValueError):
            validate_target(target, 0.39, 2)

    def test_cost_is_daily_amount_not_sum_of_cumulative_cost(self):
        daily = pd.DataFrame({
            "return": [0.1, -0.05], "cost": [0.01, 0.0],
            "bench": [0.02, 0.03], "turnover": [0.5, 0.0],
            "cost_amount": [100.0, 0.0],
        })
        metrics = calculate_metrics(daily)
        self.assertAlmostEqual(metrics.total_return, 1.09 * 0.95 - 1)
        self.assertAlmostEqual(metrics.benchmark_return, 1.02 * 1.03 - 1)
        self.assertEqual(metrics.total_cost, 100.0)


if __name__ == "__main__":
    unittest.main()
