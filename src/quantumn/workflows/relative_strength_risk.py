"""Fixed risk comparisons after the 2026 result has already been observed."""
from __future__ import annotations

import argparse
from dataclasses import asdict, replace
from datetime import date, datetime, timezone
from hashlib import sha256
import html
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

from quantumn.backtest.qlib_runner import run_qlib_backtest
from quantumn.backtest.attribution import attribute_profit
from quantumn.backtest.report import calculate_metrics, write_report
from quantumn.config import ResearchConfig
from quantumn.data.health import DataHealthReport, inspect_execution_prices
from quantumn.portfolio.risk_budget import volatility_exposure
from quantumn.portfolio.weights import TargetPortfolio, ranked_equal_weights
from quantumn.strategies.rebalance import decision_schedule
from quantumn.workflows.relative_strength_study import _execution_audit


VARIANTS = {'baseline30':(30,False),'broad60':(60,False),'volatility_budget30':(30,True)}
LABELS = {'baseline30':'原组合：30只、95%仓位','broad60':'分散组合：60只、95%仓位',
          'volatility_budget30':'30只、10%波动预算'}


def run(study: Path) -> Path:
    import qlib
    from qlib.data import D
    os.environ.setdefault('MLFLOW_DISABLE_AGENT_HINT','1')
    output = study / ('risk_comparison_' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    output.mkdir()
    registration={'created_at_utc':datetime.now(timezone.utc).isoformat(),'source':str(study.resolve()),
                  'status':'exploration: both 2018-2025 and 2026 already seen; no fresh holdout',
                  'factor':'unchanged stable_strength saved scores',
                  'variants':VARIANTS,'window':60,'annual_volatility_target':.10,'maximum_exposure':.95,
                  'missing_history':'cash for that target; no selected-stock replacement',
                  'schedule':'same monthly decisions; following trading day open',
                  'parameter_search':False,
                  'reference':'https://www.nber.org/papers/w22208',
                  'note':'mechanism-inspired, not a reproduction of inverse-variance paper scaling'}
    (output/'registered_comparison.json').write_text(json.dumps(registration,ensure_ascii=False,indent=2),encoding='utf-8')
    rows, forecasts, audits = [], [], []
    for phase in ('development','holdout'):
        source=study/phase/'backtests/stable_strength'
        manifest=json.loads((source/'summary.json').read_text(encoding='utf-8'))
        fields=dict(manifest['config'])
        for key in ('start','end','evaluation_start'): fields[key]=date.fromisoformat(fields[key])
        for key in ('data_dir','output_dir'): fields[key]=Path(fields[key])
        base=ResearchConfig(**fields)
        digest=sha256((source/'scores.csv').read_bytes()).hexdigest()
        table=pd.read_csv(source/'scores.csv',parse_dates=['asof_date']).rename(columns={'symbol':'instrument','asof_date':'datetime'})
        scores=table.set_index(['instrument','datetime']).score
        qlib.init(provider_uri=str(base.data_dir),region='cn',kernels=1,logging_level='WARNING')
        full=pd.DatetimeIndex(D.calendar(freq='day'))
        calendar=full[(full>=pd.Timestamp(base.start)) & (full<=pd.Timestamp(base.end))]
        decisions=decision_schedule(calendar,'monthly')
        first_position=full.get_indexer([calendar[0]])[0]
        if first_position<60: raise ValueError('insufficient risk history calendar')
        history_calendar=full[(full>=full[first_position-60]) & (full<=calendar[-1])]
        symbols=sorted(scores.index.get_level_values('instrument').unique())
        prices=D.features(symbols,['$open','$close','$volume'],start_time=history_calendar[0],end_time=calendar[-1])
        prices.columns=['open','close','volume']
        closes=prices.close.unstack('instrument').reindex(history_calendar)
        for variant,(count,budget) in VARIANTS.items():
            print(f'Simulation: {phase}/{variant}',flush=True)
            targets=[]
            for decision,execution in decisions.items():
                relatives=ranked_equal_weights(scores.xs(decision,level='datetime'),count)
                estimate=volatility_exposure(closes,decision,relatives)
                exposure=estimate.exposure if budget else .95
                targets.append(TargetPortfolio(decision,execution,{s:w*exposure for s,w in relatives.items() if w*exposure>0},1-exposure))
                forecasts.append({'phase':phase,'variant':variant,'decision_date':decision,'effective_date':execution,
                                  'valid_history':estimate.valid_history,'annual_volatility':estimate.annualized_volatility,
                                  'target_exposure':exposure})
            config=replace(base,name=variant,top_n=count,config_hash=sha256((base.config_hash+variant+json.dumps(registration,sort_keys=True)).encode()).hexdigest())
            result=run_qlib_backtest(config,scores,targets[0].decision_date,targets[0].effective_date,targets=targets)
            destination=output/phase/variant
            metadata={**manifest['metadata'],'risk_comparison':registration,'source_scores_sha256':digest}
            health=DataHealthReport(len(prices),len(calendar),base.lookback_days)
            inspect_execution_prices(health,{t.effective_date:list(t.weights) for t in targets},prices,missing_policy=base.missing_execution_price_policy)
            health.write(destination)
            write_report(destination,config,scores,targets,result,metadata,health)
            audit=_execution_audit(destination,prices,calendar)
            audit.update({'phase':phase,'variant':variant})
            if variant=='baseline30':
                original=pd.read_csv(source/'daily.csv',index_col=0,parse_dates=True)
                if not original.index.equals(result.daily.index) or not np.allclose(original.account,result.daily.account,rtol=1e-10,atol=1e-5):
                    raise ValueError('explicit-weight baseline changed original simulation')
                audit['baseline_account_matches_original']=True
            audits.append(audit)
            saved=pd.read_csv(destination/'daily.csv',index_col=0,parse_dates=True)
            book=attribute_profit(pd.read_csv(destination/'holdings.csv'),pd.read_csv(destination/'trades.csv'),saved,base.initial_cash)
            book.stocks.to_csv(destination/'stock_profit.csv',index=False,encoding='utf-8-sig')
            audit['account_reconciliation_error_max']=float(book.daily.reconciliation_error.abs().max())
            for period,frame in {'all':saved,**{str(y):f for y,f in saved.groupby(saved.index.year)}}.items():
                metrics=asdict(calculate_metrics(frame))
                b=(1+frame.bench).cumprod().to_numpy()
                peak=np.maximum.accumulate(np.r_[1.,b])[1:]
                rows.append({'phase':phase,'variant':variant,'period':period,**metrics,
                             'net_excess':metrics['total_return']-metrics['benchmark_return'],
                             'benchmark_drawdown':float((b/peak-1).min()),
                             'realized_annual_volatility':float(frame.net_return.std(ddof=1)*np.sqrt(252))})
            print(f'Done {phase}/{variant}: net {rows[-1]["total_return"]:.2%}',flush=True)
        if sha256((source/'scores.csv').read_bytes()).hexdigest()!=digest: raise ValueError('original scores changed')
    pd.DataFrame(rows).to_csv(output/'comparison.csv',index=False,encoding='utf-8-sig')
    pd.DataFrame(forecasts).to_csv(output/'risk_forecasts.csv',index=False,encoding='utf-8-sig')
    (output/'execution_audits.json').write_text(json.dumps(audits,ensure_ascii=False,indent=2),encoding='utf-8')
    report(output)
    return output


def report(output: Path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter
    plt.rcParams['font.sans-serif']=['Microsoft YaHei','SimHei','DejaVu Sans']
    plt.rcParams['axes.unicode_minus']=False
    table=pd.read_csv(output/'comparison.csv',dtype={'period':str})
    fig,axes=plt.subplots(2,2,figsize=(14,9),layout='constrained')
    colors=['#2563eb','#16a34a','#d97706']
    for col,phase in enumerate(('development','holdout')):
        for color,variant in zip(colors,VARIANTS):
            frame=pd.read_csv(output/phase/variant/'daily.csv',index_col=0,parse_dates=True)
            equity=frame.net_equity_index
            axes[0,col].plot(equity,label=LABELS[variant],color=color)
            peak=np.maximum.accumulate(np.r_[1.,equity.to_numpy()])[1:]
            axes[1,col].plot(equity.index,equity/peak-1,color=color)
        benchmark=(1+frame.bench).cumprod()
        axes[0,col].plot(benchmark,label='沪深300',color='#444',linestyle='--')
        axes[1,col].plot(benchmark.index,benchmark/np.maximum.accumulate(np.r_[1.,benchmark.to_numpy()])[1:]-1,color='#444',linestyle='--')
        axes[0,col].set_title('2018—2025 已见探索' if phase=='development' else '2026 截至9月23日（已见探索）')
        axes[0,col].set_ylabel('扣费净值');axes[0,col].legend(fontsize=9)
        axes[1,col].yaxis.set_major_formatter(PercentFormatter(1));axes[1,col].set_ylabel('回撤')
    fig.suptitle('同一稳定强势评分：分散持仓与波动预算固定比较',fontsize=16)
    fig.savefig(output/'risk_comparison.png',dpi=155);plt.close(fig)
    forecasts=pd.read_csv(output/'risk_forecasts.csv')
    lines=['# 稳定强势：风险结构比较','','公式保持不变，只比较预先固定的三种持仓规则；未扫描参数。',
           '**2018—2025及2026都已看过。本报告是探索，不能作为新的样本外证明。**','',
           '波动预算：用决策日前60个交易日的选中股票等权组合收盘收益估计年化波动，仓位=min(95%,10%/估计波动)。每月调整一次，次交易日开盘成交。',
           '10%是事先设置的风险目标，不保证实际波动或回撤低于10%；缺失完整历史时该次目标持有现金，不替换股票。',
           '这借鉴[波动管理研究](https://www.nber.org/papers/w22208)的减险思路，不等于论文公式复现，也不是新预测因子。','',
           '| 时段 | 规则 | 扣费累计收益 | 基准收益 | 超额 | 最大回撤 | 基准回撤 | 实现年化波动 |',
           '| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |']
    for r in table.loc[table.period.eq('all')].itertuples():
        lines.append(f'| {r.phase} | {LABELS[r.variant]} | {r.total_return:.2%} | {r.benchmark_return:.2%} | {r.net_excess:.2%} | {r.max_drawdown:.2%} | {r.benchmark_drawdown:.2%} | {r.realized_annual_volatility:.2%} |')
    lines += ['', '| 时段 | 波动预算平均目标仓位 | 最低—最高 | 缺失历史现金目标次数 |','| --- | ---: | --- | ---: |']
    for phase in ('development','holdout'):
        f=forecasts.loc[forecasts.phase.eq(phase)&forecasts.variant.eq('volatility_budget30')]
        lines.append(f'| {phase} | {f.target_exposure.mean():.2%} | {f.target_exposure.min():.2%}—{f.target_exposure.max():.2%} | {int((~f.valid_history).sum())} |')
    lines += ['','## 条件检查','']
    for r in table.loc[table.phase.eq('holdout') & table.period.eq('all')].itertuples():
        passed=r.net_excess>0 and r.max_drawdown>=r.benchmark_drawdown
        lines.append(f'- {LABELS[r.variant]}：跑赢基准={r.net_excess>0}；回撤不大于基准={r.max_drawdown>=r.benchmark_drawdown}；两项条件{"通过，但仍是已见探索" if passed else "未通过"}。')
    lines += ['','不改变风险条件，不扫描目标波动或持仓数量直到结果变好。10%波动预算降低回撤，同时可能减少收益；是否适合取决于用户的评价目标。']
    lines += ['','原30只组合通过同样的显式权重接口重新成交，与原账户逐日对齐；所有版本检查次日开盘成交、报价及扣费复合。',
              '异常持仓报价保留，各版本 execution_audits.json 与 holding_quote_issues.csv 给出统计；不把模拟直接视作实盘。','',
              '![风险结构比较](risk_comparison.png)','',
              '完整年度指标见comparison.csv；逐次仓位估计见risk_forecasts.csv；各组合保留原始分数、目标、成交和持仓。']
    (output/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    content='<html><meta charset="utf-8"><style>body{font-family:Microsoft YaHei,sans-serif;max-width:1200px;margin:30px auto}img{width:100%}pre{white-space:pre-wrap;line-height:1.6}</style><body><img src="risk_comparison.png"><pre>'
    content+=html.escape('\n'.join(l for l in lines if not l.startswith('![')))+'</pre></body></html>'
    (output/'report.html').write_text(content,encoding='utf-8')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study-dir',type=Path,required=True)
    print('Report: '+str(run(parser.parse_args().study_dir).resolve()),flush=True)


if __name__=='__main__': main()
