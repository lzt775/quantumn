"""One fixed price-volume hypothesis with independent incremental screening."""
from __future__ import annotations

import argparse
from dataclasses import asdict, replace
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import tomllib
from uuid import uuid4

import numpy as np
import pandas as pd

from quantumn.config import load_config
from quantumn.data.binary_quotes import read_binary_slice
from quantumn.data.forward_returns import EvaluationQuotes,build_forward_returns
from quantumn.data.quote_history import read_monthly_history
from quantumn.data.scored_market import ScoredMarket
from quantumn.factors.base import FactorFeature,FactorSpec
from quantumn.factors.evaluation import evaluate_factor
from quantumn.factors.incremental import conditional_rank_ic
from quantumn.factors.study_statistics import block_mean_interval,summarize_periods
from quantumn.factors.volume_confirmation import VolumeConfirmationParameters,calculate_volume_confirmation
from quantumn.workflows.relative_strength_study import _execution_audit
from quantumn.workflows.research import run_from_market


SIGNAL='volume_confirmation'
CONTROLS=('price_trend','low_residual_risk','market_adjusted_strength','low_volatility',
          'volume_weighted_reversal','stable_strength')


def save_json(path: Path, value: dict):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')


def audit_raw(data_dir, scores, parameters, destination):
    calendar=pd.DatetimeIndex(pd.read_csv(data_dir/'calendars/day.txt',header=None)[0])
    rows=[]
    for decision,frame in scores.groupby(level='datetime'):
        symbol=frame.index[0][0]
        position=int(calendar.get_loc(decision))
        stop=position-parameters.skip_days+1
        first=stop-parameters.formation_days
        beginning=first-parameters.volume_days
        close=read_binary_slice(data_dir,symbol,'close',beginning-1,stop)
        market=read_binary_slice(data_dir,'SH000300','close',first-1,stop)
        volume=read_binary_slice(data_dir,symbol,'volume',beginning,stop)
        r=close[parameters.volume_days+1:]/close[parameters.volume_days:-1]-1
        m=market[1:]/market[:-1]-1
        beta=np.linalg.lstsq(np.c_[np.ones(len(m)),m],r,rcond=None)[0][1]
        activity=np.array([np.log(volume[k]/np.exp(np.log(volume[k-parameters.volume_days:k]).mean()))
                           for k in range(parameters.volume_days,len(volume))])
        expected=float(np.corrcoef(r-beta*m,activity)[0,1])
        actual=float(frame[SIGNAL].iloc[0])
        rows.append({'symbol':symbol,'decision_date':decision,'actual':actual,'independent':expected,
                     'absolute_error':abs(actual-expected)})
    table=pd.DataFrame(rows)
    table.to_csv(destination/'formula_checks.csv',index=False,encoding='utf-8-sig')
    error=float(table.absolute_error.max())
    if not np.isfinite(error) or error>1e-10: raise ValueError('raw-binary formula audit failed')
    return {'samples':len(table),'maximum_error':error,'bounded_quote_slices':True}


def run_period(destination,base,parameters,settings,reference,phase):
    from qlib.data import D
    destination.mkdir()
    print(f'Reading {phase}: {base.start} to {base.end}',flush=True)
    history=read_monthly_history(base.data_dir,base.universe,base.start,base.end,12,include_initial=True)
    market=D.features([base.benchmark],['$close'],start_time=history.calendar[0],end_time=base.end.isoformat()).iloc[:,0].droplevel('instrument')
    calculated=calculate_volume_confirmation(history.prices,history.calendar,history.candidates,market,parameters)
    calculated.values.to_csv(destination/'calculation_snapshots.csv',encoding='utf-8-sig')
    calculated.coverage.to_csv(destination/'native_coverage.csv',encoding='utf-8-sig')
    ref_path=reference/phase/'shared_scores.csv'
    digest=sha256(ref_path.read_bytes()).hexdigest()
    previous=pd.read_csv(ref_path,parse_dates=['datetime']).set_index(['instrument','datetime']).stable_strength
    common=calculated.scores.join(previous,how='inner').dropna()
    if common.empty: raise ValueError('no common candidate scores')
    common.to_csv(destination/'shared_scores.csv',encoding='utf-8-sig')
    raw_audit=audit_raw(base.data_dir,common,parameters,destination)
    calendar=history.calendar[(history.calendar>=pd.Timestamp(base.start))&(history.calendar<=pd.Timestamp(base.end))]
    quotes=EvaluationQuotes(calendar,history.prices[['open','close','volume']],history.qlib_version)
    labels=build_forward_returns(common[SIGNAL],quotes,settings['horizons'])
    labels.to_csv(destination/'labels.csv',index=False,encoding='utf-8-sig')
    known=[]
    for symbol,day in [('SH600745','2025-10-14'),('SZ302132','2025-02-24')]:
        timestamp=pd.Timestamp(day)
        selected=labels.loc[labels.symbol.eq(symbol)&labels.entry_date.le(timestamp)&labels.exit_date.ge(timestamp)]
        known.append({'symbol':symbol,'date':day,'planned_labels':len(selected),'valid_labels':int(selected.label_status.eq('valid').sum())})
    save_json(destination/'known_price_event_labels.json',{'events':known})
    summaries,intervals,results=[],[],{}
    for name in (SIGNAL,*CONTROLS):
        inputs=common[name].rename('score').reset_index().rename(columns={'instrument':'symbol','datetime':'decision_date'})
        factor_labels=labels.drop(columns='score').merge(inputs,on=['symbol','decision_date'],validate='many_to_one')
        result=evaluate_factor(factor_labels,settings['groups'])
        results[name]=result
        output=destination/'evaluations'/name;output.mkdir(parents=True)
        result.by_date.to_csv(output/'by_date.csv',index=False,encoding='utf-8-sig')
        result.groups.to_csv(output/'groups.csv',index=False,encoding='utf-8-sig')
        result.observations.to_csv(output/'observations.csv',index=False,encoding='utf-8-sig')
        table=summarize_periods(result,pd.Timestamp(base.evaluation_start));table.insert(0,'factor',name)
        summaries.append(table)
        primary=result.by_date.loc[result.by_date.horizon.eq(settings['primary_horizon'])]
        for metric in ('rank_ic','high_minus_low'):
            mean,low,high=block_mean_interval(primary[metric],settings['bootstrap_block'],settings['bootstrap_trials'],settings['seed'])
            intervals.append({'factor':name,'metric':metric,'mean':mean,'ci_low':low,'ci_high':high})
    partial=conditional_rank_ic(common,labels,SIGNAL,CONTROLS,settings['primary_horizon'])
    partial.to_csv(destination/'conditional_ic_by_date.csv',index=False,encoding='utf-8-sig')
    mean,low,high=block_mean_interval(partial.rank_ic,settings['bootstrap_block'],settings['bootstrap_trials'],settings['seed'])
    summaries=pd.concat(summaries,ignore_index=True)
    summaries.to_csv(destination/'predictive.csv',index=False,encoding='utf-8-sig')
    pd.DataFrame(intervals).to_csv(destination/'uncertainty.csv',index=False,encoding='utf-8-sig')
    metadata={'common_scores':len(common),'score_dates':common.index.get_level_values('datetime').nunique(),
              'native_scores':len(calculated.scores),'raw_audit':raw_audit,'conditional_ic':{'mean':mean,'ci_low':low,'ci_high':high},
              'reference_sha256':digest,'seen_data':True,'qlib_version':history.qlib_version,
              'known_anomaly_valid_labels':sum(e['valid_labels'] for e in known)}
    if sha256(ref_path.read_bytes()).hexdigest()!=digest: raise ValueError('reference scores changed')
    save_json(destination/'summary.json',metadata)
    print(f'Done {phase}: {len(common):,} common scores; conditional IC {mean:.4f} [{low:.4f},{high:.4f}]',flush=True)
    return history,market,common,calculated,results,metadata


def run_backtests(destination,base,data,parameters):
    history,market,common,calculated,_,_=data
    calendar=history.calendar[(history.calendar>=pd.Timestamp(base.start))&(history.calendar<=pd.Timestamp(base.end))]
    audits={}
    for name in (SIGNAL,'low_residual_risk'):
        config=replace(base,name=name,factor_name=name,lookback_days=parameters.formation_days)
        features=history.universe_quotes.copy()
        features['score']=common[name].reindex(features.index)
        count=parameters.formation_days+parameters.volume_days
        features['input_count']=np.where(features.score.notna(),count,np.nan)
        features['beta']=calculated.values.beta.reindex(features.index)
        spec=FactorSpec(name,parameters.formation_days,'precomputed','precomputed','input_count',
                        'complete_count',count,(FactorFeature('beta','precomputed'),))
        scored=ScoredMarket(config,spec,calendar,features,market.reindex(calendar),common[name].rename('score'),
                           history.qlib_version,history.last_data_date,'monthly')
        print(f'Simulation: {destination.name}/{name}',flush=True)
        path,_=run_from_market(scored,destination/'backtests'/name,project_root=base.data_dir.parent.parent)
        audits[name]=_execution_audit(path,history.prices,calendar)
    save_json(destination/'backtest_audits.json',audits)


def run(config_path:Path)->Path:
    raw=tomllib.loads(config_path.read_text(encoding='utf-8'))
    base=load_config(config_path)
    parameters=VolumeConfirmationParameters(**raw['factor_parameters'])
    settings=raw['study']
    reference=(config_path.resolve().parent.parent/settings['reference_study']).resolve()
    if settings['primary_horizon']!=20 or settings['horizons']!=[5,20] or settings['groups']!=5:
        raise ValueError('the fixed research protocol uses primary20,secondary5,groups5')
    suffix=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid4().hex[:8]
    root=base.output_dir/f'volume_confirmation_study_{suffix}';root.mkdir()
    source=Path(__file__).resolve().parents[1]
    hashes={str(p.relative_to(source)):sha256(p.read_bytes()).hexdigest() for p in source.rglob('*.py')}
    save_json(root/'registered_plan.json',{'created_at_utc':datetime.now(timezone.utc).isoformat(),
        'base':base.to_manifest(),'parameters':asdict(parameters),'settings':settings,'source_sha256':hashes,
        'candidate_budget':'one fixed positive volume-return correlation; no sign flip, window grid, weights or top-N tuning',
        'formula':'volume_anomaly=log(V_t)-mean(log(V_t-20:t-1)); beta=cov(r,m)/var(m); signal=corr(r-beta*m,volume_anomaly) over60 ending decision-5',
        'controls':CONTROLS,'score_policy':'positive full O/C/V; 80 consecutive valid inputs; abs close return>.50 flags input; no constant-activity score',
        'label_policy':'next open to open+20 trading days; primary20,secondary5; complete holding quotes; no fill; groups assigned before missing outcomes',
        'gate':'primary IC/spread/conditional IC 95% moving-block CI lower>0; >=5/8 positive annual IC and spread;2025 IC and spread>0;no known anomalous valid labels',
        'backtest_policy':'only if development prediction gate passes: candidate and low residual risk,top30,95%,same fees/monthly;2026 is seen diagnostic',
        'seen_periods':'all2018-2025 and2026 are already seen; no new independent validation; historical idea selection bias not eliminated',
        'references':['https://www.nber.org/papers/w4193','https://arxiv.org/abs/2601.06499v3'],
        'reference_limit':'inspired hypothesis,not exact Alpha191 reconstruction; index/US research does not verify this A-share formula'})
    print(f'Registered: {root}',flush=True)
    development=run_period(root/'development',base,parameters,settings,reference,'development')
    predictive=pd.read_csv(root/'development/predictive.csv',dtype={'period':str})
    uncertainty=pd.read_csv(root/'development/uncertainty.csv').query('factor == @SIGNAL').set_index('metric')
    annual=predictive.loc[predictive.factor.eq(SIGNAL)&predictive.horizon.eq(20)&predictive.period.str.fullmatch(r'\d{4}')]
    last=annual.set_index('period').loc['2025']
    partial=development[-1]['conditional_ic']
    checks={'ic_interval_positive':bool(uncertainty.loc['rank_ic','ci_low']>0),
            'spread_interval_positive':bool(uncertainty.loc['high_minus_low','ci_low']>0),
            'incremental_interval_positive':bool(partial['ci_low']>0),
            'positive_ic_years_ge5':bool(annual.mean_rank_ic.gt(0).sum()>=5),
            'positive_spread_years_ge5':bool(annual.mean_high_minus_low.gt(0).sum()>=5),
            '2025_ic_and_spread_positive':bool(last.mean_rank_ic>0 and last.mean_high_minus_low>0),
            'no_known_anomalous_labels':development[-1]['known_anomaly_valid_labels']==0}
    passed=all(checks.values())
    save_json(root/'development_gate.json',{'checks':checks,'passed':passed,'locked_before_recent_diagnostics':True})
    print(f'Development gate: {checks}',flush=True)
    recent_base=replace(base,start=date.fromisoformat(settings['recent_start']),end=date.fromisoformat(settings['recent_end']),evaluation_start=date(2026,1,6))
    recent=run_period(root/'recent',recent_base,parameters,settings,reference,'holdout')
    if passed:
        run_backtests(root/'development',base,development,parameters)
        run_backtests(root/'recent',recent_base,recent,parameters)
    after={str(p.relative_to(source)):sha256(p.read_bytes()).hexdigest() for p in source.rglob('*.py')}
    if after!=hashes: raise ValueError('research source changed during study')
    save_json(root/'summary.json',{'signal':SIGNAL,'development_gate_passed':passed,'backtest_run':passed,
                                 'all_periods_seen':True,'source_unchanged':True,'development':development[-1],'recent':recent[-1]})
    from quantumn.reporting.volume_confirmation_study import write_report
    write_report(root)
    print(f'Report: {root/"report.html"}',flush=True)
    return root


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,default=Path('configs/volume_confirmation_study.toml'))
    run(parser.parse_args().config)


if __name__=='__main__':main()
