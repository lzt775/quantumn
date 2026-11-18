"""Independent regression oracle, causality and price availability contracts."""
import unittest
import numpy as np
import pandas as pd

from quantumn.factors.relative_strength import RelativeStrengthParameters, calculate_relative_strength


class RelativeStrengthTest(unittest.TestCase):
    def setUp(self):
        self.calendar = pd.bdate_range("2023-01-01", periods=230)
        rng = np.random.default_rng(42)
        m = rng.normal(.0002, .009, len(self.calendar))
        r = .0015 + 1.2 * m + rng.normal(0, .004, len(m))
        self.benchmark = pd.Series(100*np.cumprod(1+m), index=self.calendar)
        cl = 10*np.cumprod(1+r)
        self.bars = pd.DataFrame({"open": cl, "close": cl, "volume": 100.}, index=self.calendar)
        self.prices = pd.concat({"A": self.bars}, names=["instrument", "datetime"])
        self.date = self.calendar[190]
        self.candidates = self.prices.loc[[('A', self.date)]]

    def calculate(self, prices=None, benchmark=None):
        return calculate_relative_strength(self.prices if prices is None else prices, self.calendar,
            self.candidates, self.benchmark if benchmark is None else benchmark)

    def test_matches_ols_oracle_and_retains_intercept_information(self):
        row = self.calculate().values.iloc[0]
        r = self.bars.close.pct_change(fill_method=None).iloc[45:171].to_numpy()
        m = self.benchmark.pct_change(fill_method=None).iloc[45:171].to_numpy()
        intercept,beta = np.linalg.lstsq(np.column_stack((np.ones(len(m)), m)), r, rcond=None)[0]
        adjusted = r-beta*m
        self.assertAlmostEqual(row.beta, beta, places=12)
        self.assertAlmostEqual(row.alpha_mean, intercept, places=12)
        self.assertGreater(row.alpha_mean, .0005)
        self.assertAlmostEqual(row.market_adjusted_strength, adjusted.sum()/(np.sqrt(126)*adjusted.std(ddof=1)),places=12)
        self.assertEqual(row.formation_end, self.calendar[170])
        self.assertAlmostEqual(row.smooth_strength,row.market_adjusted_strength*(1-row.jump_share),places=12)

    def test_skipped_and_future_prices_do_not_change_formation_components(self):
        original = self.calculate().values
        changed = self.prices.copy()
        changed.loc[changed.index.get_level_values('datetime') > self.calendar[170], ['open','close']] *= 1.03
        actual = self.calculate(changed).values
        for col in ('beta','alpha_mean','market_adjusted_strength','smooth_strength','price_trend'):
            pd.testing.assert_series_equal(original[col], actual[col])

    def test_missing_quotes_market_and_extreme_past_return_are_rejected(self):
        for field,value in (('close',np.nan),('volume',0.)):
            with self.subTest(field=field):
                changed=self.prices.copy(); changed.loc[('A',self.calendar[100]),field]=value
                self.assertTrue(self.calculate(changed).scores.empty)
        market=self.benchmark.copy(); market.iloc[100]=np.nan
        self.assertTrue(self.calculate(benchmark=market).scores.empty)
        changed=self.prices.copy(); changed.loc[('A',self.calendar[100]),['open','close']]*=2
        self.assertTrue(self.calculate(changed).scores.empty)

    def test_exact_market_clone_has_no_fabricated_alpha(self):
        bars=self.bars.copy(); bars[['open','close']]=np.column_stack((self.benchmark,self.benchmark))
        result=self.calculate(pd.concat({'A':bars},names=['instrument','datetime']))
        self.assertTrue(result.scores.empty)
        with self.assertRaises(ValueError): RelativeStrengthParameters(skip_days=-1)

    def test_composite_ranks_only_available_historical_components(self):
        frames = {'A': self.bars.copy(), 'B': self.bars.copy(), 'C': self.bars.copy()}
        for i, name in enumerate(('B', 'C'), start=1):
            frames[name][['open', 'close']] *= np.exp(np.arange(len(self.calendar))[:, None] * i * .0005)
        prices = pd.concat(frames, names=['instrument', 'datetime'])
        candidates = prices.loc[prices.index.get_level_values('datetime') == self.date]
        result = calculate_relative_strength(prices, self.calendar, candidates, self.benchmark)
        components = result.values[['market_adjusted_strength', 'low_residual_risk']].dropna()
        expected = components.rank(pct=True).mean(axis=1).rename('stable_strength')
        pd.testing.assert_series_equal(result.values.stable_strength, expected)
        changed = prices.copy()
        changed.loc[('C', self.calendar[100]), 'volume'] = 0
        actual = calculate_relative_strength(changed, self.calendar, candidates, self.benchmark)
        self.assertNotIn(('C', self.date), actual.scores.index)


if __name__ == '__main__': unittest.main()
