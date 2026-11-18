import unittest
import numpy as np
import pandas as pd

from quantumn.portfolio.risk_budget import volatility_exposure
from quantumn.portfolio.weights import TargetPortfolio
from quantumn.backtest.qlib_runner import ScheduledWeightStrategy


class RiskBudgetTest(unittest.TestCase):
    def test_covariance_aware_estimate_and_future_invariance(self):
        dates=pd.date_range('2024-01-01',periods=7)
        a=np.array([.02,-.01,.03,-.02,.04,.01])
        b=np.array([-.01,.02,-.02,.01,-.03,.02])
        frame=pd.DataFrame({'A':np.r_[1,np.cumprod(1+a)],'B':np.r_[1,np.cumprod(1+b)]},index=dates)
        result=volatility_exposure(frame,dates[4],{'A':.5,'B':.5},window=4,target=.05)
        expected=np.std((a[:4]+b[:4])/2,ddof=1)*np.sqrt(252)
        self.assertAlmostEqual(result.annualized_volatility,expected)
        self.assertAlmostEqual(result.exposure,min(.95,.05/expected))
        frame.loc[dates[5]:]*=100
        self.assertEqual(result,volatility_exposure(frame,dates[4],{'A':.5,'B':.5},window=4,target=.05))

    def test_missing_history_holds_cash_and_zero_volatility_does_not_lever(self):
        dates=pd.date_range('2024-01-01',periods=4)
        frame=pd.DataFrame({'A':[1.,1.,1.,1.]},index=dates)
        self.assertEqual(volatility_exposure(frame,dates[-1],{'A':1.},window=3).exposure,.95)
        frame.loc[dates[1],'A']=np.nan
        result=volatility_exposure(frame,dates[-1],{'A':1.},window=3)
        self.assertFalse(result.valid_history)
        self.assertEqual(result.exposure,0.)

    def test_scheduled_account_weights_keep_cash_without_double_scaling(self):
        decision=pd.Timestamp('2024-01-02'); trade=pd.Timestamp('2024-01-03')
        target=TargetPortfolio(decision,trade,{'A':.2,'B':.3},.5)
        strategy=ScheduledWeightStrategy(signal=pd.Series(dtype=float),targets=[target])
        self.assertEqual(strategy.generate_target_weight_position(None,None,trade,trade),{'A':.2,'B':.3})
        self.assertEqual(strategy.risk_degree,1.)
        with self.assertRaisesRegex(ValueError,'no prescribed target'):
            strategy.generate_target_weight_position(None,None,pd.Timestamp('2024-01-04'),trade)
        with self.assertRaisesRegex(ValueError,'sum to one'):
            ScheduledWeightStrategy(signal=pd.Series(dtype=float),targets=[TargetPortfolio(decision,trade,{'A':.8},.5)])


if __name__=='__main__': unittest.main()
