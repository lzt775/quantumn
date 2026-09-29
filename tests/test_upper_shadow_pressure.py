"""Numerical, history, timing, and reusable-query contracts for the new factor."""

from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from qlib_fixture import write_qlib_dataset
from quantumn.config import load_config
from quantumn.data.health import valid_candidate_mask
from quantumn.data.qlib_provider import QlibMarketData
from quantumn.data.queries import BASE_QUOTE_FEATURES, merge_feature_queries
from quantumn.data.snapshots import write_factor_snapshot
from quantumn.factors.base import FactorFeature
from quantumn.factors.factory import make_factor
from quantumn.portfolio.weights import ranked_equal_weights


class UpperShadowPressureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.calendar = pd.bdate_range("2024-01-02", periods=60)
        cls.asof = cls.calendar[39]
        bars = pd.DataFrame(
            {"open": 9.0, "close": 9.0, "high": 10.0, "low": 8.0, "volume": 100.0},
            index=cls.calendar,
        )
        bars.loc[cls.calendar[35:40], "volume"] = 200.0
        cls.inputs = {"SH990001": bars}
        no_shadow = bars.copy()
        no_shadow[["open", "close"]] = 10.0
        cls.inputs["SH990002"] = no_shadow
        average_volume = bars.copy()
        average_volume["volume"] = 100.0
        cls.inputs["SH990003"] = average_volume
        flat = bars.copy()
        flat[["open", "close", "high", "low"]] = 9.0
        cls.inputs["SH990004"] = flat
        cls.invalid_symbols = []
        for offset, (field, value) in enumerate((
            ("high", np.nan), ("volume", np.nan), ("volume", 0.0),
            ("high", 8.0), ("high", np.inf), ("volume", np.inf), ("low", -1.0),
        ), start=5):
            symbol = f"SH99{offset:04d}"
            invalid = bars.copy()
            # Earliest required day: outside the score window, inside a volume window.
            invalid.loc[cls.calendar[16], field] = value
            cls.inputs[symbol] = invalid
            cls.invalid_symbols.append(symbol)
        outside = bars.copy()
        outside.loc[cls.calendar[15], "high"] = np.nan
        cls.inputs["SH990012"] = outside
        cls.inputs["SH990013"] = bars.iloc[17:].copy()
        future = bars.copy()
        future.loc[cls.calendar[40:], "close"] = 8.0
        future.loc[cls.calendar[40:], "volume"] = 10000.0
        cls.inputs["SH990014"] = future
        for symbol, volume in (("SH990015", 90.0), ("SH990016", 30.0)):
            below_average = average_volume.copy()
            below_average.loc[cls.calendar[35:40], "volume"] = volume
            cls.inputs[symbol] = below_average
        data_dir = Path(cls.temporary.name)
        write_qlib_dataset(data_dir, cls.calendar, cls.inputs)
        config = load_config(Path(__file__).resolve().parents[1] / "configs" / "research.toml")
        cls.config = replace(
            config, data_dir=data_dir, start=cls.calendar[0].date(), end=cls.calendar[-1].date(),
            evaluation_start=cls.calendar[30].date(),
        )
        cls.factor = make_factor("upper_shadow_pressure", 5)
        cls.market = QlibMarketData(cls.config, cls.factor)
        cls.features = cls.market.universe_features()

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def test_expression_matches_independent_arithmetic_and_ranking(self):
        bars = self.inputs["SH990001"]
        shadow = (bars["high"] - bars[["open", "close"]].max(axis=1)) / (bars["high"] - bars["low"] + 1e-12)
        relative_volume = bars["volume"] / bars["volume"].rolling(20, min_periods=20).mean()
        expected = -(shadow * relative_volume).rolling(5, min_periods=5).mean().loc[self.asof]
        scores = self.market.decision_scores([self.asof], self.features).droplevel("datetime")
        self.assertAlmostEqual(scores["SH990001"], expected, places=7)
        self.assertLess(scores["SH990001"], 0)
        for symbol in ("SH990002", "SH990004"):
            with self.subTest(symbol=symbol):
                self.assertEqual(scores[symbol], 0)
        self.assertAlmostEqual(scores["SH990003"], -0.5, places=7)
        self.assertEqual(ranked_equal_weights(scores.loc[["SH990001", "SH990002"]], 1), {"SH990002": 1.0})

    def test_below_average_volume_keeps_nonzero_pressure_and_order(self):
        frame = self.features.xs(self.asof, level="datetime")
        # Both would be zero under the old excess-volume cutoff, despite
        # different volume and identical shadows. V2 must retain this difference.
        for symbol in ("SH990015", "SH990016"):
            with self.subTest(symbol=symbol):
                self.assertTrue(valid_candidate_mask(frame, self.factor)[symbol])
                self.assertGreater(frame.loc[symbol, "relative_volume"], 0)
                self.assertLess(frame.loc[symbol, "relative_volume"], 1)
                self.assertLess(frame.loc[symbol, "score"], 0)
        self.assertGreater(frame.loc["SH990016", "score"], frame.loc["SH990015", "score"])

    def test_complete_nested_history_rejects_missing_and_invalid_inputs(self):
        frame = self.features.xs(self.asof, level="datetime")
        mask = valid_candidate_mask(frame, self.factor)
        self.assertEqual(self.factor.required_history_days, 24)
        self.assertTrue(mask["SH990001"])
        for symbol in [*self.invalid_symbols, "SH990013"]:
            with self.subTest(symbol=symbol):
                self.assertFalse(mask[symbol])
                self.assertEqual(frame.loc[symbol, "valid_bar_count"], 23)
        # A missing day just outside the required window must not exclude this score.
        self.assertTrue(mask["SH990012"])
        early = self.features.xs(self.calendar[22], level="datetime")
        self.assertFalse(valid_candidate_mask(early, self.factor)["SH990001"])

    def test_future_quotes_do_not_change_decision_score(self):
        frame = self.features.xs(self.asof, level="datetime")
        self.assertEqual(frame.loc["SH990001", "score"], frame.loc["SH990014", "score"])

    def test_snapshot_retains_excluded_rows_and_intermediate_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write_factor_snapshot(Path(directory), self.features, [self.asof], self.factor)
            snapshot = pd.read_csv(path).set_index("symbol")
        self.assertEqual(snapshot["asof_date"].unique().tolist(), [self.asof.date().isoformat()])
        self.assertFalse(snapshot.loc["SH990005", "valid_candidate"])
        for column in ("volume_mean", "upper_shadow_ratio", "relative_volume", "daily_pressure"):
            self.assertIn(column, snapshot)


class FactorQueryTest(unittest.TestCase):
    def test_named_queries_deduplicate_and_reject_conflicts(self):
        same = FactorFeature("open", "$open")
        queries = merge_feature_queries(BASE_QUOTE_FEATURES, (same, FactorFeature("high", "$high")))
        self.assertEqual([item.name for item in queries], ["open", "close", "volume", "high"])
        with self.assertRaises(ValueError):
            merge_feature_queries(BASE_QUOTE_FEATURES, (FactorFeature("open", "$high"),))

    def test_configuration_keeps_pressure_window_and_history_separate(self):
        path = Path(__file__).resolve().parents[1] / "configs" / "upper_shadow_pressure.toml"
        config = load_config(path)
        factor = make_factor(config.factor_name, config.lookback_days)
        self.assertEqual(config.lookback_days, 5)
        self.assertEqual(factor.version, "2")
        self.assertEqual(factor.required_history_days, 24)
        self.assertEqual(make_factor(config.factor_name, 10).required_history_days, 29)
        with self.assertRaises(ValueError):
            make_factor(config.factor_name, 1)


if __name__ == "__main__":
    unittest.main()
