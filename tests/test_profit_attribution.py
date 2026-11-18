import unittest

import pandas as pd

from quantumn.backtest.attribution import attribute_profit


class ProfitAttributionTest(unittest.TestCase):
    def history(self):
        dates = pd.date_range('2024-01-02', periods=3)
        held = pd.DataFrame({'date': [dates[0], dates[0], dates[1], dates[1], dates[2]],
                             'symbol': ['A', 'CASH', 'A', 'CASH', 'CASH'],
                             'market_value': [550., 499., 600., 499., 1147.]})
        trades = pd.DataFrame({'trade_date': [dates[0], dates[2]], 'symbol': ['A', 'A'],
                               'side': ['buy', 'sell'], 'trade_value': [500., -650.], 'cost': [1., 2.]})
        daily = pd.DataFrame({'account': [1049., 1099., 1147.], 'cost_amount': [1., 0., 2.]}, index=dates)
        return held, trades, daily

    def test_buy_hold_and_full_sell_reconcile_independent_cash_book(self):
        result = attribute_profit(*self.history(), 1000.)
        self.assertEqual(result.stocks.profit.tolist(), [50., 50., 50.])
        self.assertEqual(result.daily.net_profit.tolist(), [49., 50., 48.])
        self.assertEqual(result.daily.reconciliation_error.abs().max(), 0.)
        self.assertAlmostEqual(result.stocks.return_contribution.iloc[-1], 50./1099.)

    def test_corrupt_fee_or_incomplete_account_history_is_rejected(self):
        held, trades, daily = self.history()
        with self.assertRaisesRegex(ValueError, 'daily fees'):
            attribute_profit(held, trades.assign(cost=[1., 3.]), daily, 1000.)
        with self.assertRaisesRegex(ValueError, 'account change'):
            attribute_profit(held, trades, daily, 1100.)

    def test_missing_book_value_is_not_treated_as_zero_ownership(self):
        held, trades, daily = self.history()
        held.loc[0,'market_value']=float('nan')
        with self.assertRaisesRegex(ValueError,'finite'):
            attribute_profit(held,trades,daily,1000.)


if __name__ == '__main__':
    unittest.main()
