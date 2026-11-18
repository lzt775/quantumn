import unittest
from pathlib import Path
import tempfile

import numpy as np
import pandas as pd

from quantumn.data.relative_activity import relative_log_activity
from quantumn.data.binary_quotes import read_binary_slice
from quantumn.factors.volume_confirmation import VolumeConfirmationParameters,calculate_volume_confirmation


class VolumeConfirmationTest(unittest.TestCase):
    def inputs(self):
        calendar=pd.bdate_range('2024-01-01',periods=120)
        rng=np.random.default_rng(404)
        market=rng.normal(.0004,.01,len(calendar)-1)
        stock=.7*market+rng.normal(.0002,.013,len(market))
        close=np.r_[10,10*np.cumprod(1+stock)]
        volume=np.exp(rng.normal(10,.3,len(calendar)))
        frame=pd.DataFrame({'open':close*.997,'close':close,'volume':volume},index=calendar)
        prices=pd.concat({'A':frame},names=['instrument','datetime'])
        decision=calendar[105]
        candidates=prices.loc[[('A',decision)]]
        benchmark=pd.Series(np.r_[100,100*np.cumprod(1+market)],index=calendar)
        return prices,calendar,candidates,benchmark

    def test_independent_ols_and_relative_volume_oracle(self):
        prices,calendar,candidates,benchmark=self.inputs()
        row=calculate_volume_confirmation(prices,calendar,candidates,benchmark).values.iloc[0]
        bars=prices.xs('A')
        # Decision position105, skipped5: exactly positions41 through100.
        r=bars.close.to_numpy()[41:101]/bars.close.to_numpy()[40:100]-1
        m=benchmark.to_numpy()[41:101]/benchmark.to_numpy()[40:100]-1
        beta=np.linalg.lstsq(np.c_[np.ones(60),m],r,rcond=None)[0][1]
        activity=[]
        for i in range(41,101):
            activity.append(np.log(bars.volume.iloc[i]/np.exp(np.log(bars.volume.iloc[i-20:i]).mean())))
        expected=np.corrcoef(r-beta*m,activity)[0,1]
        self.assertAlmostEqual(row.volume_confirmation,expected,places=13)
        self.assertAlmostEqual(row.beta,beta,places=13)
        self.assertEqual(row.formation_start,calendar[41])
        self.assertEqual(row.formation_end,calendar[100])
        self.assertEqual(row.input_count,80)

    def test_future_skipped_prices_and_constant_volume_units_do_not_change_signal(self):
        prices,calendar,candidates,benchmark=self.inputs()
        expected=calculate_volume_confirmation(prices,calendar,candidates,benchmark).values.iloc[0].volume_confirmation
        changed=prices.copy()
        changed['volume']*=10000
        changed.loc[('A',slice(calendar[101],None)),['open','close']]*=2
        result=calculate_volume_confirmation(changed,calendar,candidates,benchmark).values.iloc[0].volume_confirmation
        self.assertAlmostEqual(result,expected,places=12)

    def test_invalid_nested_history_and_constant_activity_have_no_fabricated_score(self):
        prices,calendar,candidates,benchmark=self.inputs()
        for field,value,date in [('volume',0.,calendar[25]),('close',np.nan,calendar[50]),('close',1e9,calendar[60])]:
            with self.subTest(field=field,value=value):
                changed=prices.copy();changed.loc[('A',date),field]=value
                result=calculate_volume_confirmation(changed,calendar,candidates,benchmark)
                self.assertTrue(pd.isna(result.values.iloc[0].volume_confirmation))
        result=calculate_volume_confirmation(prices.assign(volume=100.),calendar,candidates,benchmark)
        self.assertTrue(pd.isna(result.values.iloc[0].volume_confirmation))

    def test_activity_excludes_current_from_baseline_and_never_pads_missing(self):
        values=pd.Series([1.,1.,1.,4.,4.,4.])
        result=relative_log_activity(values,3)
        self.assertAlmostEqual(result.iloc[3],np.log(4))
        changed=values.copy();changed.iloc[1]=0
        self.assertTrue(pd.isna(relative_log_activity(changed,3).iloc[3]))
        with self.assertRaises(ValueError): VolumeConfirmationParameters(skip_days=-1)

    def test_binary_slice_preserves_offset_and_missing_tail(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            folder=root/'features/a';folder.mkdir(parents=True)
            path=folder/'close.day.bin'
            np.array([2,10,20,30],dtype='<f4').tofile(path)
            np.testing.assert_equal(read_binary_slice(root,'A','close',1,7),[np.nan,10,20,30,np.nan,np.nan])
            np.testing.assert_equal(read_binary_slice(root,'A','close',3,4),[20])
            np.array([2.5,10],dtype='<f4').tofile(path)
            with self.assertRaisesRegex(ValueError,'offset'):
                read_binary_slice(root,'A','close',1,4)


if __name__=='__main__': unittest.main()
