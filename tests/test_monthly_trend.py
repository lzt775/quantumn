"""Calendar boundaries, missing histories, causal inputs and adjustment-basis contracts."""

import unittest

import numpy as np
import pandas as pd

from quantumn.data.calendar_windows import calendar_month_window, month_end_dates
from quantumn.data.return_components import split_price_returns
from quantumn.factors.monthly_trend import MonthlyTrendParameters, calculate_monthly_trends
from quantumn.factors.incremental import conditional_rank_ic


class MonthlyTrendTest(unittest.TestCase):
    def setUp(self):
        self.calendar = pd.bdate_range("2022-12-01", "2024-04-03")
        rng = np.random.default_rng(7)
        close = 10 * np.exp(np.cumsum(rng.normal(0, .01, len(self.calendar))))
        self.bars = pd.DataFrame({"open": close * np.exp(rng.normal(0, .005, len(close))),
                                  "close": close, "volume": 100.}, index=self.calendar)
        self.prices = pd.concat({"SH1": self.bars}, names=["instrument", "datetime"])
        self.decision = pd.Timestamp("2024-02-29")
        self.candidates = self.prices.loc[[('SH1', self.decision)]]

    def test_leap_month_skip_and_compounding_match_direct_price_ratios(self):
        p = MonthlyTrendParameters()
        result = calculate_monthly_trends(self.prices, self.calendar, self.candidates, p)
        row = result.values.iloc[0]
        self.assertEqual(row.history_start, pd.Timestamp("2023-03-01"))
        self.assertEqual(row.history_end, pd.Timestamp("2024-01-31"))
        used = self.bars.loc["2023-03-01":"2024-01-31"]
        prior = self.bars.close.shift(1).loc[used.index]
        expected = np.prod(used.open.to_numpy() / prior.to_numpy())
        self.assertAlmostEqual(row.overnight_score, (expected - 1) / 11, places=13)
        self.assertAlmostEqual(row.overnight_log_return + row.intraday_log_return,
                               row.total_log_return, places=12)
        self.assertEqual(row.required_days, len(used))
        b = calendar_month_window(self.calendar, self.decision, 12)
        self.assertTrue(b.complete_calendar)

    def test_missing_prior_close_and_zero_volume_reject_complete_history(self):
        for field, date, value in (("close", "2023-02-28", np.nan),
                                   ("volume", "2023-08-01", 0.), ("open", "2023-05-01", np.inf)):
            with self.subTest(field=field):
                prices = self.prices.copy()
                prices.loc[("SH1", pd.Timestamp(date)), field] = value
                result = calculate_monthly_trends(prices, self.calendar, self.candidates)
                self.assertFalse(result.values.iloc[0].history_complete)
                self.assertTrue(result.scores["overnight"].empty)
        missing = self.prices.drop(("SH1", pd.Timestamp("2023-08-01")))
        self.assertFalse(calculate_monthly_trends(missing, self.calendar, self.candidates).values.iloc[0].valid)

    def test_skipped_month_and_future_prices_do_not_change_trend(self):
        original = calculate_monthly_trends(self.prices, self.calendar, self.candidates)
        changed = self.prices.copy()
        changed.loc[changed.index.get_level_values("datetime") >= "2024-02-01", ["open", "close"]] *= 7
        actual = calculate_monthly_trends(changed, self.calendar, self.candidates)
        pd.testing.assert_series_equal(actual.scores["overnight"], original.scores["overnight"])
        pd.testing.assert_series_equal(actual.scores["total"], original.scores["total"])
        truncated = self.prices.loc[self.prices.index.get_level_values("datetime") <= self.decision]
        causal = calculate_monthly_trends(truncated, self.calendar[self.calendar <= self.decision], self.candidates)
        pd.testing.assert_series_equal(causal.scores["overnight"], original.scores["overnight"])

    def test_month_ends_require_next_month_and_adjusted_split_has_no_false_gap(self):
        dates = month_end_dates(self.calendar, "2024-01-01", "2024-03-15")
        self.assertEqual(dates.tolist(), [pd.Timestamp("2024-01-31"), pd.Timestamp("2024-02-29")])
        # An exchange price halves after a 2-for-1 split, while consistently
        # adjusted open and close remain constant. All study inputs are real data.
        bars = pd.DataFrame({"open": [10., 10., 10.], "close": [10., 10., 10.],
                             "volume": 100.}, index=pd.bdate_range("2024-01-01", periods=3))
        parts = split_price_returns(bars)
        np.testing.assert_array_equal(parts.overnight_log[1:], [0., 0.])
        self.assertFalse(parts.complete[0])
        with self.assertRaises(ValueError):
            MonthlyTrendParameters(12, 12)


class ConditionalICTest(unittest.TestCase):
    def test_signal_entirely_explained_by_control_is_not_reported_as_independent(self):
        n = 30
        keys = pd.MultiIndex.from_product([[f"S{i}" for i in range(n)], [pd.Timestamp("2024-01-31")]],
                                         names=["instrument", "datetime"])
        scores = pd.DataFrame({"signal": np.arange(n), "control": np.arange(n)}, index=keys)
        labels = pd.DataFrame({"symbol": [f"S{i}" for i in range(n)],
                               "decision_date": pd.Timestamp("2024-01-31"), "horizon": 20,
                               "forward_return": np.arange(n) / 100, "label_status": "valid",
                               "entry_date": pd.Timestamp("2024-02-01"), "exit_date": pd.Timestamp("2024-02-29")})
        actual = conditional_rank_ic(scores, labels, "signal", ("control",), 20)
        self.assertTrue(pd.isna(actual.iloc[0].rank_ic))


if __name__ == "__main__":
    unittest.main()
