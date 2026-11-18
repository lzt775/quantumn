"""A fixed price-volume association hypothesis; no trading or outcome inputs."""
from dataclasses import dataclass

import numpy as np
import pandas as pd

from quantumn.data.calendar_windows import validate_calendar
from quantumn.data.relative_activity import relative_log_activity
from quantumn.data.return_components import split_price_returns


@dataclass(frozen=True)
class VolumeConfirmationParameters:
    formation_days: int = 60
    skip_days: int = 5
    volume_days: int = 20
    volatility_days: int = 20
    reversal_days: int = 5
    extreme_return: float = .5

    def __post_init__(self):
        for name in ('formation_days','volume_days','volatility_days','reversal_days'):
            if type(getattr(self,name)) is not int or getattr(self,name)<2:
                raise ValueError(f'{name} must be an integer >=2')
        if type(self.skip_days) is not int or self.skip_days<0 or not 0<self.extreme_return<1:
            raise ValueError('invalid skip or quality limit')


@dataclass(frozen=True)
class VolumeConfirmationResult:
    values: pd.DataFrame
    scores: pd.DataFrame
    coverage: pd.DataFrame


def calculate_volume_confirmation(prices: pd.DataFrame, calendar: pd.DatetimeIndex,
                                  candidates: pd.DataFrame, benchmark_close: pd.Series,
                                  parameters: VolumeConfirmationParameters = VolumeConfirmationParameters()) -> VolumeConfirmationResult:
    validate_calendar(calendar)
    for frame in (prices,candidates):
        if frame.index.names!=['instrument','datetime'] or not frame.index.is_unique:
            raise ValueError('unique instrument/datetime inputs required')
    market_close=benchmark_close.reindex(calendar).to_numpy(dtype=float)
    with np.errstate(divide='ignore',invalid='ignore'):
        market_return=market_close/np.r_[np.nan,market_close[:-1]]-1
    market_valid=np.isfinite(market_return)&(market_close>0)&(np.r_[np.nan,market_close[:-1]]>0)
    rows=[]
    for symbol, selected in candidates.groupby(level='instrument',sort=True):
        bars=prices.xs(symbol).reindex(calendar)
        parts=split_price_returns(bars)
        activity=relative_log_activity(bars.volume,parameters.volume_days).to_numpy()
        mean_volume=bars.volume.where(np.isfinite(bars.volume)&bars.volume.gt(0)).rolling(
            parameters.volume_days,min_periods=parameters.volume_days).mean().to_numpy()
        for key in selected.index:
            p=calendar.get_indexer([key[1]])[0]
            if p<0: raise ValueError('decision outside calendar')
            stop=p-parameters.skip_days+1
            first=stop-parameters.formation_days
            input_first=first-parameters.volume_days
            ranged=input_first>=1 and stop>first
            complete=int(parts.complete[input_first:stop].sum()) if ranged else 0
            required=parameters.formation_days+parameters.volume_days
            extreme=int((np.abs(parts.close_return[input_first:stop])>parameters.extreme_return).sum()) if ranged else 0
            valid=(ranged and complete==required and extreme==0 and market_valid[first:stop].all()
                   and np.isfinite(activity[first:stop]).all() and parts.quote_valid[p])
            row={'instrument':symbol,'datetime':key[1],
                 'formation_start':calendar[first] if ranged else pd.NaT,
                 'formation_end':calendar[stop-1] if ranged else pd.NaT,
                 'input_start':calendar[input_first] if ranged else pd.NaT,
                 'input_count':complete,'extreme_days':extreme,'valid_inputs':bool(valid),
                 'beta':np.nan,'adjusted_mean':np.nan,'adjusted_volatility':np.nan,'activity_volatility':np.nan,
                 'volume_confirmation':np.nan,'price_trend':np.nan,'low_residual_risk':np.nan,
                 'market_adjusted_strength':np.nan,'low_volatility':np.nan,'volume_weighted_reversal':np.nan}
            if valid:
                r,m=parts.close_return[first:stop],market_return[first:stop]
                centered=m-m.mean()
                variance=float(centered@centered)
                if variance>1e-12:
                    beta=float((r-r.mean())@centered/variance)
                    adjusted=r-beta*m
                    volatility=float(np.std(adjusted,ddof=1))
                    v=activity[first:stop]
                    v_vol=float(np.std(v,ddof=1))
                    if volatility>1e-8 and v_vol>1e-8:
                        row.update(beta=beta,adjusted_mean=float(adjusted.mean()),
                                   adjusted_volatility=volatility,activity_volatility=v_vol,
                                   volume_confirmation=float(np.corrcoef(adjusted,v)[0,1]),
                                   price_trend=float(np.expm1(np.log1p(r).sum())),
                                   low_residual_risk=-volatility,
                                   market_adjusted_strength=float(np.sqrt(len(r))*adjusted.mean()/volatility))
            vol_first=p-parameters.volatility_days+1
            if vol_first>=1 and parts.complete[vol_first:p+1].all():
                row['low_volatility']=-float(np.std(parts.close_return[vol_first:p+1],ddof=1))
            rev_first=p-parameters.reversal_days+1
            rev_input=rev_first-parameters.volume_days+1
            if rev_input>=1 and parts.complete[rev_input:p+1].all():
                relative=bars.volume.to_numpy()[rev_first:p+1]/mean_volume[rev_first:p+1]
                row['volume_weighted_reversal']=-float(np.mean(parts.close_return[rev_first:p+1]*relative))
            rows.append(row)
    values=pd.DataFrame(rows).set_index(['instrument','datetime']).sort_index()
    names=['volume_confirmation','price_trend','low_residual_risk','market_adjusted_strength',
           'low_volatility','volume_weighted_reversal']
    scores=values[names].dropna()
    coverage=values.groupby(level='datetime').agg(candidates=('valid_inputs','size'),
        valid_inputs=('valid_inputs','sum'),extreme_flagged=('extreme_days',lambda x:int(x.gt(0).sum())))
    coverage['shared_scores']=scores.groupby(level='datetime').size().reindex(coverage.index,fill_value=0)
    return VolumeConfirmationResult(values,scores,coverage)
