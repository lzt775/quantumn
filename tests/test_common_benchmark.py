import unittest

import pandas as pd

from quantumn.backtest.benchmark import equal_weight_schedule, summarize_matched_accounts


class CommonBenchmarkTest(unittest.TestCase):
    def test_whole_pool_and_top_names_use_only_that_days_scores(self):
        a, b, c, d = pd.to_datetime(["2024-01-30", "2024-01-31", "2024-02-01", "2024-02-02"])
        keys = pd.MultiIndex.from_tuples(
            [("A", a), ("B", a), ("B", c), ("C", c)], names=["instrument", "datetime"],
        )
        scores = pd.Series([1., 2., 3., 2.], index=keys)
        common = {"invested_fraction": .8, "max_single_weight": .8}
        pool = equal_weight_schedule(scores, {a: b, c: d}, top_n=None, **common)
        ranked = equal_weight_schedule(scores, {a: b, c: d}, top_n=1, **common)
        self.assertEqual([t.weights for t in pool], [{"B": .4, "A": .4}, {"B": .4, "C": .4}])
        self.assertEqual([t.weights for t in ranked], [{"B": .8}, {"B": .8}])
        self.assertEqual([t.effective_date for t in pool], [b, d])
        self.assertAlmostEqual(pool[0].cash_weight, .2)
        with self.assertRaisesRegex(ValueError, "exactly"):
            equal_weight_schedule(scores, {a: b}, top_n=None, **common)

    def test_fee_deduction_year_boundary_and_common_index(self):
        dates = pd.to_datetime(["2025-12-31", "2026-01-05"])
        pool = pd.DataFrame({"return": [.1, -.1], "cost": [.01, 0.], "bench": [0., .03],
                             "account": [1090., 981.], "cash": [100., 100.],
                             "cost_amount": [10., 0.], "turnover": [.5, 0.]}, index=dates)
        table, path = summarize_matched_accounts({"pool": pool}, 1000., pool_key="pool")
        local = table.loc[table.strategy.eq("pool")].set_index("period")
        self.assertAlmostEqual(local.loc["all", "total_return"], -.019)
        self.assertAlmostEqual(local.loc["2026", "net_excess_vs_index"], -.13)
        self.assertAlmostEqual(local.loc["2026", "max_drawdown"], -.1)
        self.assertAlmostEqual(path.loc[path.strategy.eq("index"), "equity"].iloc[-1], 1.03)
        with self.assertRaisesRegex(ValueError, "calendar or benchmark"):
            summarize_matched_accounts({"pool": pool, "other": pool.assign(bench=0.)}, 1000., pool_key="pool")


if __name__ == "__main__":
    unittest.main()
