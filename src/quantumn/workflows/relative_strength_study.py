"""Bounded mechanism search, real simulations, locked selection, one untouched period."""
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

from quantumn.backtest.report import calculate_metrics
from quantumn.config import load_config
from quantumn.data.forward_returns import EvaluationQuotes, build_forward_returns
from quantumn.data.quote_history import read_monthly_history
from quantumn.data.scored_market import ScoredMarket
from quantumn.factors.base import FactorFeature, FactorSpec
from quantumn.factors.evaluation import evaluate_factor
from quantumn.factors.relative_strength import RelativeStrengthParameters, calculate_relative_strength
from quantumn.factors.study_statistics import block_mean_interval, summarize_periods
from quantumn.workflows.evaluate import write_evaluation
from quantumn.workflows.research import run_from_market
from quantumn.workflows.study import write_json


def _save_score(path, series):
    series.rename('score').reset_index().rename(columns={'instrument':'symbol','datetime':'asof_date'}).to_csv(
        path,index=False,encoding='utf-8-sig')


def _execution_audit(run_dir: Path, prices: pd.DataFrame, calendar: pd.DatetimeIndex) -> dict:
    quotes = prices[['open','close','volume']].reset_index().rename(columns={'instrument':'symbol','datetime':'date'})
    trades = pd.read_csv(run_dir/'trades.csv',parse_dates=['decision_date','trade_date'])
    joined=trades.rename(columns={'trade_date':'date'}).merge(quotes,on=['symbol','date'],how='left',validate='many_to_one')
    values=joined[['open','close','volume']].to_numpy()
    if not (np.isfinite(values).all() and (values>0).all()):
        raise ValueError('filled trade has invalid original quotes')
    if not np.allclose(joined.simulated_price,joined.open,rtol=1e-6,atol=1e-6):
        raise ValueError('fill differs from actual open')
    if not np.all(calendar.get_indexer(trades.trade_date)-calendar.get_indexer(trades.decision_date)==1):
        raise ValueError('fill timing differs from next trading day')
    holdings=pd.read_csv(run_dir/'holdings.csv',parse_dates=['date'])
    held=holdings.loc[holdings.symbol.ne('CASH')].merge(quotes,on=['symbol','date'],how='left',validate='many_to_one')
    invalid=(~np.isfinite(held[['open','close','volume']].to_numpy()) | (held[['open','close','volume']].to_numpy()<=0)).any(axis=1)
    held.loc[invalid].to_csv(run_dir/'holding_quote_issues.csv',index=False,encoding='utf-8-sig')
    good=np.isfinite(held.close)&held.close.gt(0)
    if not np.allclose(held.loc[good,'simulated_price'],held.loc[good,'close'],rtol=1e-6,atol=1e-6):
        raise ValueError('available close differs from position valuation')
    daily=pd.read_csv(run_dir/'daily.csv',index_col=0,parse_dates=True)
    if not np.allclose((1+daily['return']-daily.cost).cumprod(),daily.net_equity_index,rtol=1e-12):
        raise ValueError('net equity compound check failed')
    return {'fills_checked':len(trades),'held_rows_checked':len(held),'held_invalid_quote_rows':int(invalid.sum()),
            'held_invalid_quote_dates':int(held.loc[invalid,'date'].nunique()),'open_fill_timing_and_net_compounding_passed':True}


def run_period(root: Path, base, parameters, settings, variants) -> dict:
    root.mkdir(parents=True)
    print(f'Reading real historical inputs: {root.name} {base.start} to {base.end}',flush=True)
    history=read_monthly_history(base.data_dir,base.universe,base.start,base.end,12,include_initial=True)
    from qlib.data import D
    benchmark_frame=D.features([base.benchmark],['$close'],start_time=history.calendar[0],end_time=base.end.isoformat())
    benchmark=benchmark_frame.iloc[:,0].droplevel('instrument').rename('close')
    calculated=calculate_relative_strength(history.prices,history.calendar,history.candidates,benchmark,parameters)
    calculated.values.to_csv(root/'calculation_snapshots.csv',encoding='utf-8-sig')
    calculated.coverage.reset_index().to_csv(root/'coverage.csv',index=False,encoding='utf-8-sig')
    common=calculated.scores
    common.to_csv(root/'shared_scores.csv',encoding='utf-8-sig')
    actual_calendar=history.calendar[(history.calendar>=pd.Timestamp(base.start)) & (history.calendar<=pd.Timestamp(base.end))]
    quotes=EvaluationQuotes(actual_calendar,history.prices[['open','close','volume']],history.qlib_version)
    horizon=settings['primary_horizon']
    labels=build_forward_returns(common[variants[0]].rename('score'),quotes,[horizon])
    predictive,portfolios,uncertainty,audits=[],[],[],{}
    print(f'{len(common):,} shared historical scores; simulating {len(variants)} fixed variants',flush=True)
    for name in variants:
        print(f'Simulation: {root.name}/{name}',flush=True)
        scores=common[name].rename('score')
        days=parameters.volatility_days if name=='low_volatility' else parameters.formation_days
        config=replace(base,name=name,factor_name=name,lookback_days=days)
        features=history.universe_quotes.copy()
        features['score']=scores.reindex(features.index)
        # A precomputed data contract: the complete formation has been validated by the calculator.
        features['input_count']=np.where(features['score'].notna(),days,np.nan)
        features['beta']=calculated.values.beta.reindex(features.index)
        features['alpha_mean']=calculated.values.alpha_mean.reindex(features.index)
        features['residual_volatility']=calculated.values.residual_volatility.reindex(features.index)
        spec=FactorSpec(name,days,'precomputed by relative_strength.py','precomputed complete input count',
            'input_count','complete_count',days,tuple(FactorFeature(n,'precomputed') for n in ('beta','alpha_mean','residual_volatility')))
        data=ScoredMarket(config,spec,actual_calendar,features,benchmark.reindex(actual_calendar),scores,
            history.qlib_version,history.last_data_date,'monthly')
        signal_dir=root/'signals'/name; signal_dir.mkdir(parents=True)
        _save_score(signal_dir/'scores.csv',scores)
        source={'kind':'signals_only','config':config.to_manifest(),
                'metadata':{'factor_spec':asdict(spec),'parameters':asdict(parameters),'calculator':'relative_strength.py'}}
        write_json(signal_dir/'summary.json',source)
        factor_labels=labels.drop(columns='score').merge(scores.reset_index().rename(
            columns={'instrument':'symbol','datetime':'decision_date'}),on=['symbol','decision_date'],validate='many_to_one')
        result=evaluate_factor(factor_labels,settings['groups'])
        write_evaluation(signal_dir,source,quotes,result,(horizon,),settings['groups'])
        table=summarize_periods(result,pd.Timestamp(base.evaluation_start));table.insert(0,'factor',name)
        predictive.append(table)
        mean,lo,hi=block_mean_interval(result.by_date.rank_ic,settings['bootstrap_block'],settings['bootstrap_trials'],settings['seed'])
        uncertainty.append({'factor':name,'rank_ic':mean,'ci_low':lo,'ci_high':hi})
        backtest_dir,_=run_from_market(data,root/'backtests'/name,project_root=base.data_dir.parent.parent)
        daily=pd.read_csv(backtest_dir/'daily.csv',index_col=0,parse_dates=True)
        periods={'all':daily,**{str(y):f for y,f in daily.groupby(daily.index.year)},
                 'selection':daily.loc[daily.index>=pd.Timestamp('2023-01-01')]}
        for period,frame in periods.items():
            if frame.empty: continue
            metrics=asdict(calculate_metrics(frame))
            portfolios.append({'factor':name,'period':period,**metrics,
                               'net_excess':metrics['total_return']-metrics['benchmark_return']})
        audits[name]=_execution_audit(backtest_dir,history.prices,actual_calendar)
        write_json(backtest_dir/'execution_audit.json',audits[name])
        print(f'Done {name}: net {metrics["total_return"]:.2%}; held missing quotes {audits[name]["held_invalid_quote_rows"]}',flush=True)
    pd.concat(predictive,ignore_index=True).to_csv(root/'predictive.csv',index=False,encoding='utf-8-sig')
    pd.DataFrame(portfolios).to_csv(root/'portfolio.csv',index=False,encoding='utf-8-sig')
    pd.DataFrame(uncertainty).to_csv(root/'uncertainty.csv',index=False,encoding='utf-8-sig')
    manifest={'shared_scores':len(common),'score_dates':common.index.get_level_values('datetime').nunique(),
              'period_start':str(base.start),'period_end':str(base.end),'variants':list(variants),'audits':audits,
              'formula':asdict(parameters),'original_scores_sha256':sha256((root/'shared_scores.csv').read_bytes()).hexdigest()}
    write_json(root/'summary.json',manifest)
    return manifest


def lock_selection(root: Path, settings: dict) -> dict:
    portfolio=pd.read_csv(root/'development/portfolio.csv',dtype={'period':str})
    predictive=pd.read_csv(root/'development/predictive.csv',dtype={'period':str})
    ci=pd.read_csv(root/'development/uncertainty.csv').set_index('factor')
    rows=[]
    for name in settings['candidates']:
        p=portfolio.loc[portfolio.factor.eq(name)].set_index('period')
        ep=p.loc[['2023','2024','2025']]
        ic=predictive.loc[predictive.factor.eq(name)&predictive.period.str.fullmatch(r'\d{4}')]
        checks={'ic_interval_positive':bool(ci.loc[name,'ci_low']>0),
                'positive_ic_years_ge_5':bool(ic.mean_rank_ic.gt(0).sum()>=5),
                'net_full_period_positive_and_above_benchmark':bool(p.loc['all','total_return']>0 and p.loc['all','net_excess']>0),
                'at_least_2_of_3_selection_years_above_benchmark':bool(ep.net_excess.gt(0).sum()>=2)}
        rows.append({'factor':name,'checks':checks,'eligible':all(checks.values()),
                     'selection_median_annual_excess':float(ep.net_excess.median()),
                     'selection_cumulative_excess':float(p.loc['selection','net_excess'])})
    eligible=[r for r in rows if r['eligible']]
    selected=sorted(eligible,key=lambda r:(-r['selection_median_annual_excess'],r['factor']))[0]['factor'] if eligible else None
    verdict={'locked_at_utc':datetime.now(timezone.utc).isoformat(),'candidate_results':rows,'selected':selected,
             'holdout_has_not_been_read':True,'no_parameter_changes':True,
             'holdout_policy':'do not consume 2026 if no development candidate passes; otherwise evaluate selected plus fixed controls once'}
    write_json(root/'selection_locked.json',verdict)
    return verdict


def run(config_path: Path) -> Path:
    base=load_config(config_path)
    raw=tomllib.loads(config_path.read_text(encoding='utf-8'))
    settings=raw['study']; parameters=RelativeStrengthParameters(**raw['factor_parameters'])
    suffix=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid4().hex[:8]
    root=base.output_dir/f'relative_strength_study_{suffix}';root.mkdir(parents=True)
    source_root=Path(__file__).resolve().parents[1]
    hashes={str(p.relative_to(source_root)):sha256(p.read_bytes()).hexdigest() for p in source_root.rglob('*.py')}
    write_json(root/'pre_registered.json',{'registered_before_development_results':True,'base':base.to_manifest(),
        'settings':settings,'parameters':asdict(parameters),'source_sha256':hashes,
        'source_references':['https://repub.eur.nl/pub/22252/ResidualMomentum-2011.pdf','https://arxiv.org/abs/1910.13115'],
        'formula':'beta=cov(r,m)/var(m); a=r-beta*m (retain alpha); strength=sum(a)/(sqrt(126)*std(a)); smooth=strength*(1-top5(abs(a))/sum(abs(a))); stable=.5*rank(strength)+.5*rank(-std(a))',
        'scope':'single-market-adjusted proxy; no FF3/FF5 inputs, no claim to reproduce papers or hedge portfolio beta',
        'candidate_budget':'exactly 3 fixed candidates and 3 controls; no window grid or weight tuning',
        'historical_input_policy':'same contemporaneous candidates across all 6; 126 complete days ending 20 trading days before decision; current valid O/C/V; past abs close-return>.50 flags formation unavailable',
        'portfolio':'30 equal-weight stocks,95% invested,monthly close decision,next open execution; same settings and original fees for all',
        'selection_rule':'primary 20-day IC lower interval>0; >=5/8 positive yearly IC; full net positive and above benchmark; >=2/3 of 2023-2025 net annual excess positive; eligible winner highest median 2023-2025 annual excess',
        'holdout_rule':'selected only,2026 through data end; net excess>0 and drawdown not worse than benchmark; short period is provisional not full validation',
        'seen_periods':'2018-2025 exploratory; 2026 not yet evaluated in this conversation'})
    print(f'Pre-registered bounded study: {root}',flush=True)
    run_period(root/'development',base,parameters,settings,settings['candidates']+settings['controls'])
    locked=lock_selection(root,settings)
    print(f'Selection locked: {locked}',flush=True)
    holdout=None
    if locked['selected']:
        holdout_config=replace(base,start=date.fromisoformat(settings['holdout_start']),
            end=date.fromisoformat(settings['holdout_end']),evaluation_start=date(2026,1,6))
        holdout=run_period(root/'holdout',holdout_config,parameters,settings,[locked['selected'],*settings['controls']])
    else:
        print('No candidate passed development gates; 2026 remains sealed.',flush=True)
    after={str(p.relative_to(source_root)):sha256(p.read_bytes()).hexdigest() for p in source_root.rglob('*.py')}
    if hashes!=after: raise ValueError('research source changed during study')
    write_json(root/'summary.json',{'locked':locked,'holdout':holdout,'source_unchanged':True})
    from quantumn.reporting.relative_strength_study import write_report
    write_report(root)
    print(f'Report: {root/"report.md"}',flush=True)
    return root


def main():
    parser=argparse.ArgumentParser(description='Bounded real-data market-adjusted strength search')
    parser.add_argument('--config',type=Path,default=Path('configs/relative_strength_study.toml'))
    run(parser.parse_args().config)


if __name__=='__main__': main()
