"""Read-only stock profit and price-event audit of the completed experiment."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pandas as pd

from quantumn.backtest.attribution import attribute_profit
from quantumn.backtest.diagnostics import fee_breakdown, saved_path_returns


def run(study: Path) -> Path:
    output = study / ('risk_diagnostics_' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    output.mkdir()
    summary, events, extremes = [], [], []
    for phase in ('development', 'holdout'):
        for source in sorted((study / phase / 'backtests').iterdir()):
            daily = pd.read_csv(source / 'daily.csv', index_col=0, parse_dates=True)
            held = pd.read_csv(source / 'holdings.csv', parse_dates=['date'])
            trades = pd.read_csv(source / 'trades.csv', parse_dates=['trade_date', 'decision_date'])
            config = json.loads((source / 'summary.json').read_text(encoding='utf-8'))['config']
            proof = {name: sha256((source/name).read_bytes()).hexdigest()
                     for name in ('daily.csv', 'holdings.csv', 'trades.csv', 'scores.csv')}
            result = attribute_profit(held, trades, daily, config['initial_cash'])
            target = output / phase / source.name
            target.mkdir(parents=True)
            result.stocks.to_csv(target / 'stock_profit.csv', index=False, encoding='utf-8-sig')
            result.daily.to_csv(target / 'account_profit.csv', encoding='utf-8-sig')
            equity = daily.account
            peak_values = equity.cummax().clip(lower=config['initial_cash'])
            dd = equity / peak_values - 1
            trough = dd.idxmin()
            before = equity.loc[:trough]
            if before.max() > config['initial_cash']:
                peak_date = before.idxmax()
                peak_value = float(equity.loc[peak_date])
                mask = (result.stocks.date > peak_date) & (result.stocks.date <= trough)
                cash_mask = (daily.index > peak_date) & (daily.index <= trough)
            else:
                peak_date = None
                peak_value = config['initial_cash']
                mask = result.stocks.date <= trough
                cash_mask = daily.index <= trough
            loss = result.stocks.loc[mask].groupby('symbol').profit.sum().sort_values()
            loss.rename('profit').to_csv(target / 'drawdown_contributors.csv', encoding='utf-8-sig')
            fees = float(daily.loc[cash_mask, 'cost_amount'].sum())
            if not np.isclose((loss.sum()-fees)/peak_value, dd.loc[trough], atol=1e-10):
                raise ValueError('drawdown attribution did not reconcile')
            monthly = daily.groupby(daily.index.to_period('M')).apply(lambda x: pd.Series({
                'net_return': (1+x.net_return).prod()-1, 'benchmark_return': (1+x.bench).prod()-1,
                'cost_amount': x.cost_amount.sum(), 'turnover': x.turnover.sum()}))
            monthly.to_csv(target / 'monthly.csv', encoding='utf-8-sig')
            for symbol, day in [('SH600745','2025-10-14'), ('SZ302132','2025-02-24')]:
                timestamp = pd.Timestamp(day)
                if not daily.index.min() <= timestamp <= daily.index.max():
                    continue
                event = result.stocks.loc[result.stocks.symbol.eq(symbol) & result.stocks.date.eq(timestamp)]
                events.append({'phase':phase,'factor':source.name,'symbol':symbol,'date':day,
                    'beginning_value':float(event.beginning_value.sum()),
                    'ending_value':float(event.ending_value.sum()), 'trade_value':float(event.trade_value.sum()),
                    'profit':float(event.profit.sum())})
            stocks = held.loc[held.symbol.ne('CASH')].sort_values(['symbol','date']).copy()
            positions = pd.Series(np.arange(len(daily)),index=daily.index)
            stocks['calendar_position'] = stocks.date.map(positions)
            stocks['price_move'] = stocks.groupby('symbol').simulated_price.pct_change(fill_method=None)
            consecutive = stocks.groupby('symbol').calendar_position.diff().eq(1)
            outlier = stocks.loc[consecutive & stocks.price_move.abs().gt(.5), ['date','symbol','price_move']]
            for record in outlier.to_dict('records'):
                matched = result.stocks.loc[result.stocks.symbol.eq(record['symbol']) & result.stocks.date.eq(record['date'])]
                extremes.append({'phase':phase,'factor':source.name, **record,'profit':float(matched.profit.sum())})
            fees_detail = fee_breakdown(trades,config['buy_cost'],config['sell_cost'],config['min_cost'])
            record = {'phase':phase, 'factor':source.name, **saved_path_returns(daily), **fees_detail,
                'max_drawdown':float(dd.loc[trough]), 'peak_date':str(peak_date.date()) if peak_date is not None else 'initial_cash',
                'trough_date':str(trough.date()), 'peak_account':peak_value,
                'drawdown_profit':float(loss.sum()),'drawdown_fees':fees,
                'drawdown_fee_contribution':fees/peak_value,
                'reconciliation_error_max':float(result.daily.reconciliation_error.abs().max()),
                'extreme_held_price_moves':len(outlier),'source_sha256':proof}
            summary.append(record)
            for name, digest in proof.items():
                if sha256((source/name).read_bytes()).hexdigest() != digest:
                    raise ValueError('source changed during read-only attribution')
    pd.DataFrame(events).to_csv(output / 'known_price_events.csv',index=False,encoding='utf-8-sig')
    pd.DataFrame(extremes,columns=['phase','factor','date','symbol','price_move','profit']).to_csv(
        output / 'extreme_held_price_moves.csv',index=False,encoding='utf-8-sig')
    (output / 'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    write_report(output, summary)
    return output


def write_report(output: Path, summary: list) -> None:
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter
    plt.rcParams['font.sans-serif'] = ['Microsoft YaHei', 'SimHei', 'DejaVu Sans']
    plt.rcParams['axes.unicode_minus'] = False
    data = output / 'holdout' / 'stable_strength'
    monthly = pd.read_csv(data / 'monthly.csv',index_col=0)
    loss = pd.read_csv(data / 'drawdown_contributors.csv',index_col=0).profit
    selected = next(r for r in summary if r['phase']=='holdout' and r['factor']=='stable_strength')
    fig, axes = plt.subplots(1,2,figsize=(13,5),layout='constrained')
    x=np.arange(len(monthly))
    axes[0].bar(x-.18,monthly.net_return,.36,label='稳定强势组合（净）',color='#2563eb')
    axes[0].bar(x+.18,monthly.benchmark_return,.36,label='沪深300',color='#64748b')
    axes[0].set_xticks(x,monthly.index,rotation=40)
    axes[0].yaxis.set_major_formatter(PercentFormatter(1))
    axes[0].set_title('2026年月度收益；9月截至23日')
    axes[0].legend(); axes[0].axhline(0,color='gray',linewidth=.8)
    losses=loss.head(10)/selected['peak_account']
    losses.loc['交易费用']=-selected['drawdown_fee_contribution']
    axes[1].barh(losses.index,losses,color=['#dc2626']*10+['#64748b'])
    axes[1].invert_yaxis();axes[1].xaxis.set_major_formatter(PercentFormatter(1))
    axes[1].set_title(f"最大回撤贡献（峰值资产占比）\n{selected['peak_date']} 至 {selected['trough_date']}")
    fig.suptitle('只解释已完成的模拟；2026已看过，后续修改属于探索',fontsize=14)
    fig.savefig(output / 'risk_attribution.png',dpi=160);plt.close(fig)
    rows=['# 稳定强势因子：风险诊断','','逐只股票账面损益减交易费用与每日账户变化核对，原始分数和回测文件保持不变。',
          '这解释模拟器的估值，停牌或缺失报价沿用的估值仍需独立审计。','',
          '| 时段 | 净收益 | 最大回撤 | 峰值日 | 最低点 | 回撤中费用贡献 |',
          '| --- | ---: | ---: | --- | --- | ---: |']
    for r in summary:
        if r['factor']=='stable_strength':
            rows.append(f"| {r['phase']} | {r['saved_path_net_return']:.2%} | {r['max_drawdown']:.2%} | {r['peak_date']} | {r['trough_date']} | {r['drawdown_fee_contribution']:.2%} |")
    rows += ['', '![风险归因](risk_attribution.png)', '',
             'saved_path_gross_return 只去除保存路径上的每日费用；它不是重新执行的零费用策略。',
             'CSV 保留全部股票归因、月度收益、已知异常价格日暴露及持仓价格连续跳变记录。']
    (output/'report.md').write_text('\n'.join(rows)+'\n',encoding='utf-8')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study-dir',type=Path,required=True)
    print(run(parser.parse_args().study_dir).resolve(),flush=True)


if __name__=='__main__':
    main()
