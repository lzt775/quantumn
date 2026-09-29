"""Real Qlib formulas, independent label oracle, schedule and uncertainty checks."""

from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from qlib_fixture import write_qlib_dataset
from quantumn.config import load_config
from quantumn.data.forward_returns import EvaluationQuotes, build_forward_returns
from quantumn.data.health import DataHealthReport, inspect_execution_prices, valid_candidate_mask
from quantumn.data.qlib_provider import QlibMarketData
from quantumn.factors.factory import make_factor
from quantumn.factors.study_statistics import block_mean_interval, summarize_periods
from quantumn.factors.evaluation import evaluate_factor
from quantumn.strategies.rebalance import decision_schedule
from quantumn.workflows.scoring import ScoredMarket, restrict_candidates
from quantumn.workflows.study import shared_candidates
from quantumn.backtest.exchange import ValidQuoteExchange
from quantumn.backtest.qlib_runner import run_qlib_backtest
from quantumn.backtest.report import extract_trades
from quantumn.portfolio.weights import make_target


class ReversalFormulaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.calendar = pd.bdate_range("2024-01-02", periods=55)
        rng = np.random.default_rng(42)
        bars = pd.DataFrame({"close": 10 * np.cumprod(1 + rng.normal(0, .02, 55)),
                             "volume": rng.uniform(100, 500, 55), "open": 10.}, index=cls.calendar)
        cls.bars = bars.astype("float32").astype(float)
        future = bars.copy()
        future.loc[cls.calendar[40:], ["close", "volume"]] *= 9
        invalid = bars.copy()
        invalid.loc[cls.calendar[16], "volume"] = 0
        outside = bars.copy()
        outside.loc[cls.calendar[15], "volume"] = np.nan
        write_qlib_dataset(Path(cls.temp.name), cls.calendar,
                           {"SH1": bars, "SH2": future, "SH3": invalid, "SH4": outside})
        config = load_config(Path(__file__).resolve().parents[1] / "configs/research.toml")
        cls.config = replace(config, data_dir=Path(cls.temp.name), start=cls.calendar[0].date(),
                             end=cls.calendar[-1].date(), evaluation_start=cls.calendar[30].date())
        cls.features = {}
        for name in ("short_term_reversal", "volume_weighted_reversal"):
            cls.features[name] = QlibMarketData(cls.config, make_factor(name, 5)).universe_features()

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_actual_qlib_formulas_match_independent_pandas_and_ignore_future(self):
        returns = self.bars["close"].pct_change(fill_method=None)
        relative = self.bars["volume"] / self.bars["volume"].rolling(20, min_periods=20).mean()
        expected = {"short_term_reversal": -returns.rolling(5, min_periods=5).mean(),
                    "volume_weighted_reversal": -(returns * relative).rolling(5, min_periods=5).mean()}
        for name, features in self.features.items():
            with self.subTest(factor=name):
                actual = features.xs("SH1")["score"].loc[self.calendar[24:40]]
                np.testing.assert_allclose(actual, expected[name].loc[actual.index], atol=1e-7)
                self.assertEqual(features.loc[("SH1", self.calendar[39]), "score"],
                                 features.loc[("SH2", self.calendar[39]), "score"])

    def test_nested_history_validity_and_exact_boundary(self):
        factor = make_factor("volume_weighted_reversal", 5)
        features = self.features[factor.name]
        mask = valid_candidate_mask(features.xs(self.calendar[39], level="datetime"), factor)
        self.assertEqual(factor.required_history_days, 24)
        self.assertFalse(mask["SH3"])
        self.assertTrue(mask["SH4"])
        self.assertFalse(valid_candidate_mask(features.xs(self.calendar[22], level="datetime"), factor)["SH1"])
        self.assertTrue(valid_candidate_mask(features.xs(self.calendar[23], level="datetime"), factor)["SH1"])


class StudyContractTest(unittest.TestCase):
    def test_existing_position_can_be_sold_after_leaving_signal_universe(self):
        dates = pd.bdate_range("2024-01-02", periods=9)
        bars = pd.DataFrame({"open": 10., "close": 10., "volume": 10000., "factor": 1., "change": 0.}, index=dates)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            write_qlib_dataset(path, dates, {"SH1": bars, "SH2": bars, "SH000300": bars})
            (path / "instruments/csi300.txt").write_text(
                f"SH1\t{dates[0]:%Y-%m-%d}\t{dates[5]:%Y-%m-%d}\nSH2\t{dates[0]:%Y-%m-%d}\t{dates[-1]:%Y-%m-%d}\n",
                encoding="utf-8")
            config = replace(load_config(Path(__file__).resolve().parents[1] / "configs/research.toml"),
                             data_dir=path, start=dates[0].date(), end=dates[-2].date(),
                             top_n=1, initial_cash=10000., invested_fraction=.8,
                             missing_execution_price_policy="skip_missing", rebalance="every_5")
            QlibMarketData(config, make_factor("short_term_reversal", 5))
            scores = pd.Series([1., 1.], index=pd.MultiIndex.from_tuples(
                [("SH1", dates[0]), ("SH2", dates[5])], names=["instrument", "datetime"]))
            result = run_qlib_backtest(config, scores, dates[0], dates[1])
            self.assertIn("SH1", result.positions[dates[1]].get_stock_list())
            self.assertNotIn("SH1", result.positions[dates[6]].get_stock_list())
            self.assertIn("SH2", result.positions[dates[6]].get_stock_list())

    def test_real_simulator_sparse_schedule_and_missing_open_order(self):
        dates = pd.bdate_range("2024-01-02", periods=13)
        bars = pd.DataFrame({"open": 10., "close": 10., "volume": 10000., "factor": 1., "change": 0.}, index=dates)
        missing = bars.copy()
        missing.loc[dates[1], "open"] = np.nan
        with tempfile.TemporaryDirectory() as directory:
            write_qlib_dataset(Path(directory), dates, {"SH1": missing, "SH2": bars, "SH000300": bars})
            config = replace(load_config(Path(__file__).resolve().parents[1] / "configs/research.toml"),
                             data_dir=Path(directory), start=dates[0].date(), end=dates[-2].date(),
                             top_n=1, initial_cash=10000., invested_fraction=.8, max_single_weight=.8,
                             missing_execution_price_policy="skip_missing", rebalance="every_5")
            QlibMarketData(config, make_factor("short_term_reversal", 5))
            index = pd.MultiIndex.from_tuples([("SH1", dates[0]), ("SH2", dates[5]), ("SH1", dates[10])],
                                              names=["instrument", "datetime"])
            scores = pd.Series([1., 1., 1.], index=index)
            targets = [make_target(d, t, scores.xs(d, level="datetime"), 1, .8)
                       for d, t in decision_schedule(dates, "every_5").items()]
            result = run_qlib_backtest(config, scores, dates[0], dates[1])
            trades = extract_trades(result.indicator, targets)
        self.assertNotIn(str(dates[1].date()), trades["trade_date"].tolist())
        self.assertEqual(set(trades["trade_date"]), {str(dates[6].date()), str(dates[11].date())})
        self.assertEqual(set(trades["side"]), {"buy", "sell"})
        self.assertEqual(trades["simulated_price"].unique().tolist(), [10.])

    def test_simulator_does_not_fill_missing_open_at_close(self):
        exchange = object.__new__(ValidQuoteExchange)
        exchange.buy_price = exchange.sell_price = "$open"
        exchange.quote_df = pd.DataFrame({"$open": [10., np.nan, 10., 10.], "$close": [11., 11., 11., 11.],
                                          "$volume": [100., 100., 0., np.inf], "$change": 0.})
        exchange._update_limit(.095)
        self.assertEqual(exchange.quote_df["limit_buy"].tolist(), [False, True, True, True])
        self.assertEqual(exchange.quote_df["limit_sell"].tolist(), [False, True, True, True])

    def test_vectorized_labels_match_slow_oracle_with_gaps_and_unsorted_scores(self):
        calendar = pd.bdate_range("2024-01-02", periods=45)
        rng = np.random.default_rng(56)
        frames = {s: pd.DataFrame({"open": rng.uniform(10, 30, 45), "close": rng.uniform(10, 30, 45),
                                   "volume": rng.uniform(100, 500, 45)}, index=calendar) for s in ("A", "B")}
        frames["A"].loc[calendar[10], "close"] = np.nan
        frames["B"].loc[calendar[25], "volume"] = 0
        prices = pd.concat(frames, names=["instrument", "datetime"]).drop(("A", calendar[20]))
        index = pd.MultiIndex.from_product([["A", "B", "ABSENT"], calendar], names=["instrument", "datetime"])
        scores = pd.Series(rng.normal(size=len(index)), index=index).sample(frac=1, random_state=7)
        result = build_forward_returns(scores, EvaluationQuotes(calendar, prices, "test"), [1, 5, 20])
        for row in result.itertuples(index=False):
            position = calendar.get_loc(row.decision_date)
            if position + 1 + row.horizon >= len(calendar):
                self.assertEqual(row.label_status, "insufficient_future_calendar")
                continue
            if row.symbol == "ABSENT":
                self.assertEqual(row.label_status, "incomplete_future_quotes")
                continue
            path = prices.xs(row.symbol).reindex(calendar[position + 1:position + row.horizon + 2])
            values = path.to_numpy()
            valid = np.isfinite(values).all() and (values > 0).all()
            self.assertEqual(row.label_status, "valid" if valid else "incomplete_future_quotes")
            if valid:
                self.assertAlmostEqual(row.forward_return, path.iloc[-1]["open"] / path.iloc[0]["open"] - 1)

    def test_every_five_schedule_follows_trading_days_and_rejects_bad_calendar(self):
        calendar = pd.DatetimeIndex(["2024-04-29", "2024-04-30", "2024-05-06", "2024-05-07",
                                     "2024-05-08", "2024-05-09", "2024-05-10", "2024-05-13"])
        self.assertEqual(decision_schedule(calendar, "every_5"), {calendar[0]: calendar[1], calendar[5]: calendar[6]})
        self.assertEqual(len(decision_schedule(calendar, "daily")), 7)
        with self.assertRaises(ValueError):
            decision_schedule(calendar[::-1], "every_5")

    def test_candidate_intersection_only_masks_scores_and_preserves_native_snapshot(self):
        config = load_config(Path(__file__).resolve().parents[1] / "configs/research.toml")
        index = pd.MultiIndex.from_tuples([("A", pd.Timestamp("2024-01-02")),
                                           ("B", pd.Timestamp("2024-01-02"))], names=["instrument", "datetime"])
        scores = pd.Series([1., 2.], index=index)
        data = ScoredMarket(config, make_factor("momentum", 20), pd.DatetimeIndex([]),
                            pd.DataFrame({"score": scores}), pd.Series(dtype=float), scores, "test", pd.NaT, "daily")
        other = replace(data, scores=scores.iloc[1:])
        common = shared_candidates([data, other])
        signal, snapshot = restrict_candidates(data, common)
        pd.testing.assert_series_equal(signal, scores.iloc[1:])
        self.assertTrue(pd.isna(snapshot.iloc[0]["score"]))
        self.assertEqual(snapshot.iloc[0]["native_score"], 1.)
        self.assertEqual(data.features.iloc[0]["score"], 1.)

    def test_missing_execution_policy_is_explicit_and_default_still_errors(self):
        empty = pd.DataFrame(index=pd.MultiIndex.from_arrays([[], []], names=["instrument", "datetime"]))
        date = pd.Timestamp("2024-01-02")
        strict = DataHealthReport(0, 1, 5)
        inspect_execution_prices(strict, {date: ["A"]}, empty)
        self.assertTrue(strict.has_errors)
        skip = DataHealthReport(0, 1, 5)
        inspect_execution_prices(skip, {date: ["A"]}, empty, missing_policy="skip_missing")
        self.assertFalse(skip.has_errors)
        self.assertEqual(skip.issues[0].code, "missing_execution_quote")

    def test_block_interval_detects_shift_and_returns_unknown_for_short_sample(self):
        mean, low, high = block_mean_interval(np.ones(100) * .02, trials=200)
        self.assertAlmostEqual(mean, .02)
        self.assertAlmostEqual(low, .02)
        self.assertAlmostEqual(high, .02)
        self.assertTrue(np.isnan(block_mean_interval([1, 2], trials=200)[1]))
        labels = pd.DataFrame({"symbol": list("ABCD") * 2,
                               "decision_date": [pd.Timestamp("2023-12-28")] * 4 + [pd.Timestamp("2024-01-02")] * 4,
                               "horizon": 5, "score": [1, 2, 3, 4] * 2,
                               "entry_date": [pd.Timestamp("2023-12-29")] * 4 + [pd.Timestamp("2024-01-03")] * 4,
                               "exit_date": pd.Timestamp("2024-01-10"), "forward_return": [.01, .02, .03, .04] * 2,
                               "label_status": "valid"})
        summary = summarize_periods(evaluate_factor(labels, 2, 2), pd.Timestamp("2024-01-01"))
        self.assertNotIn("2023", summary["period"].tolist())
        self.assertEqual(summary.query("period == '2024'").iloc[0].decision_dates, 1)


if __name__ == "__main__":
    unittest.main()
