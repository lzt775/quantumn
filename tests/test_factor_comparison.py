"""Verify factor inputs and comparable output rows before running Qlib."""

import unittest
from pathlib import Path

import pandas as pd

from quantumn.config import load_config
from quantumn.data.health import valid_candidate_mask
from quantumn.factors.factory import make_factor
from quantumn.workflows.compare import comparison_rows, load_comparison


class FactorComparisonTest(unittest.TestCase):
    def test_low_volatility_requires_complete_return_history(self):
        factor = make_factor("low_volatility", 20)
        self.assertEqual(factor.score_expression, "0-Std(($close/Ref($close,1)-1),20)")
        self.assertEqual(factor.history_expression, "Count(($close/Ref($close,1)-1),20)")
        frame = pd.DataFrame({
            "close": [10.0, 10.0], "volume": [100.0, 100.0],
            "return_count": [20.0, 19.0], "score": [-0.01, -0.001],
        }, index=["complete", "missing_day"])
        self.assertEqual(valid_candidate_mask(frame, factor).to_dict(), {
            "complete": True, "missing_day": False,
        })

    def test_config_overrides_keep_shared_assumptions_and_distinct_hashes(self):
        path = Path(__file__).resolve().parents[1] / "configs" / "research.toml"
        baseline = load_config(path)
        variant = load_config(path, {"name": "momentum_60", "factor": "momentum", "lookback_days": 60})
        self.assertEqual(variant.buy_cost, baseline.buy_cost)
        self.assertEqual(variant.universe, baseline.universe)
        self.assertEqual(variant.lookback_days, 60)
        self.assertNotEqual(variant.config_hash, baseline.config_hash)
        with self.assertRaises(ValueError):
            load_config(path, {"buy_cost": 0})

    def test_comparison_config_and_excess_return(self):
        path = Path(__file__).resolve().parents[1] / "configs" / "compare.toml"
        _, _, variants = load_comparison(path)
        self.assertEqual([item["name"] for item in variants], [
            "momentum_20", "momentum_60", "low_volatility_20",
        ])
        metrics = {"trading_days": 2, "total_return": 0.08, "benchmark_return": 0.10,
                   "max_drawdown": -0.03, "total_turnover": 0.4, "total_cost": 30.0}
        summary = {"config": {"factor_name": "momentum", "lookback_days": 20},
                   "periods": {period: metrics for period in ("all", "research", "evaluation")},
                   "data_health": {"warning_count": 1}}
        rows = comparison_rows([("momentum_20", Path("run"), summary)])
        self.assertEqual(list(rows["period"]), ["all", "research", "evaluation"])
        self.assertAlmostEqual(rows.iloc[0]["excess_return"], -0.02)


if __name__ == "__main__":
    unittest.main()
