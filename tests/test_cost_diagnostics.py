import unittest

import pandas as pd

from quantumn.backtest.diagnostics import fee_breakdown, saved_path_returns
from quantumn.factors.selection_diagnostics import selection_by_date


class CostDiagnosticsTest(unittest.TestCase):
    def test_sell_values_use_absolute_value_and_small_orders_use_minimum(self):
        trades = pd.DataFrame({"side": ["buy", "sell", "buy"], "trade_value": [100000., -100000., 100.],
                               "cost": [50., 151., 5.]})
        result = fee_breakdown(trades, .0005, .0015, 5.)
        self.assertEqual(result["base_commission_with_floor"], 205.)
        self.assertEqual(result["impact_residual"], 1.)
        self.assertEqual(result["total_traded_value"], 200100.)
        daily = pd.DataFrame({"return": [.1, -.1], "cost": [.01, .01]})
        self.assertAlmostEqual(saved_path_returns(daily)["saved_path_gross_return"], -.01)
        self.assertAlmostEqual(saved_path_returns(daily)["saved_path_net_return"], 1.09 * .89 - 1)

    def test_missing_selected_label_is_counted_and_does_not_select_replacement(self):
        date = pd.Timestamp("2024-01-02")
        observations = pd.DataFrame({"symbol": ["A", "B", "C"], "decision_date": date, "horizon": 5,
                                     "entry_date": date + pd.Timedelta(days=1), "exit_date": date + pd.Timedelta(days=8),
                                     "label_status": ["valid", "incomplete_future_quotes", "valid"],
                                     "forward_return": [.01, float("nan"), .09], "group": [5, 5, 1]})
        targets = pd.DataFrame({"symbol": ["A", "B", "CASH"], "decision_date": date})
        result = selection_by_date(observations, targets).iloc[0]
        self.assertEqual(result.target_count, 2)
        self.assertEqual(result.valid_target_count, 1)
        self.assertAlmostEqual(result.top10_return, .01)
        self.assertAlmostEqual(result.universe_mean_return, .05)


if __name__ == "__main__":
    unittest.main()
