"""Render bounded-search results without touching quotes or selection rules."""
from pathlib import Path
import html
import json

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from quantumn.reporting.factor_study import _style


LABELS={'market_adjusted_strength':'市场调整强势','smooth_strength':'削弱跳涨的强势',
        'stable_strength':'强势＋低残差风险','price_trend':'普通中期趋势',
        'low_volatility':'20日低波动','low_residual_risk':'低残差风险'}
COLORS=['#d77930','#a2569c','#287dac','#8995a1','#3b9979','#647aba']


def write_report(root: Path):
    _style()
    manifest=json.loads((root/'summary.json').read_text())
    locked=manifest['locked']; selected=locked['selected']
    p=pd.read_csv(root/'development/portfolio.csv',dtype={'period':str})
    ic=pd.read_csv(root/'development/predictive.csv',dtype={'period':str})
    ci=pd.read_csv(root/'development/uncertainty.csv').set_index('factor')
    figures=root/'figures';figures.mkdir(exist_ok=True)
    years=[str(y) for y in range(2018,2026)]
    fig,axes=plt.subplots(2,1,figsize=(13,9),sharex=True)
    x=np.arange(len(years))
    for offset,name in enumerate(LABELS):
        yearly=p.loc[p.factor.eq(name)&p.period.isin(years)].set_index('period').reindex(years)
        yearly_ic=ic.loc[ic.factor.eq(name)&ic.period.isin(years)].set_index('period').reindex(years)
        axes[0].bar(x+(offset-2.5)*.135,yearly.net_excess*100,.135,label=LABELS[name],color=COLORS[offset])
        axes[1].bar(x+(offset-2.5)*.135,yearly_ic.mean_rank_ic,.135,color=COLORS[offset])
    axes[0].set_title('三个固定候选、三个对照：真实数据与原费用',loc='left',fontsize=17,pad=15)
    axes[0].set_ylabel('扣费收益 − 基准（百分点）');axes[1].set_ylabel('平均20日 Rank IC')
    axes[0].legend(ncol=3,fontsize=10)
    for ax in axes:ax.axhline(0,color='#596373',linewidth=.8)
    axes[1].set_xticks(x,years)
    fig.text(.08,.015,'2018—2025为已见探索；相同共同候选、月度前30只、95%仓位。年度收益来自连续账户，IC标签完整落在当年。',fontsize=10)
    fig.tight_layout(rect=(0,.04,1,1));fig.savefig(figures/'01_annual_comparison.png',dpi=165);plt.close(fig)
    fig,axes=plt.subplots(2,1,figsize=(13,8),sharex=True,gridspec_kw={'height_ratios':[2,1]})
    for i,name in enumerate(LABELS):
        daily=pd.read_csv(root/'development/backtests'/name/'daily.csv',index_col=0,parse_dates=True)
        equity=daily.net_equity_index
        axes[0].plot(equity,label=LABELS[name],color=COLORS[i],linewidth=1.25)
        peak=np.maximum.accumulate(np.r_[1.,equity.to_numpy()])[1:]
        axes[1].plot(equity.index,(equity.to_numpy()/peak-1)*100,color=COLORS[i],linewidth=1)
    bench=(1+daily.bench).cumprod()
    axes[0].plot(bench,label='沪深300基准',color='#333',linestyle='--',linewidth=1.5)
    axes[0].set_title('连续真实历史模拟：包含买卖费、最低费及冲击假设',loc='left',fontsize=16)
    axes[0].set_ylabel('扣费净值，起点＝1');axes[1].set_ylabel('回撤（%）')
    axes[0].legend(ncol=3,fontsize=10)
    fig.tight_layout();fig.savefig(figures/'02_equity.png',dpi=165);plt.close(fig)
    lines=['# 市场调整强势：限定候选研究','',
           '固定3个候选、3个对照，126日形成窗口，跳过最近20日；月度前30名、95%仓位、同一费用。',
           '只减去beta乘大盘日收益，保留alpha；不减去同窗口拟合截距。单一大盘代理不等于FF3/FF5残差动量论文复现，也不保证持仓市场中性。',
           '2018—2025均属于已见探索；规则和源码在结果之前登记，选定后才允许检查2026。','',
           '| 版本 | 全期扣费累计收益 | 基准 | 最大回撤 | 模拟费用 | 平均20日IC | IC 95%区间 |',
           '| --- | ---: | ---: | ---: | ---: | ---: | --- |']
    for name in LABELS:
        row=p.loc[p.factor.eq(name)&p.period.eq('all')].iloc[0]
        c=ci.loc[name]
        lines.append(f'| {LABELS[name]} | {row.total_return:.2%} | {row.benchmark_return:.2%} | {row.max_drawdown:.2%} | {row.total_cost:,.0f} | {c.rank_ic:.4f} | [{c.ci_low:.4f},{c.ci_high:.4f}] |')
    lines += ['', '筛选：IC区间下界>0、至少5/8年IC为正、全段扣费收益为正且高于基准、2023—2025至少2/3年扣费收益高于基准；通过者按这三年超额收益中位数选一个。','']
    for r in locked['candidate_results']:
        lines.append(f"- {LABELS[r['factor']]}：{'通过' if r['eligible'] else '未通过'}；检查结果 `{r['checks']}`。")
    holdout_verdict=None
    if selected:
        h=pd.read_csv(root/'holdout/portfolio.csv',dtype={'period':str})
        winner=h.loc[h.factor.eq(selected)&h.period.eq('all')].iloc[0]
        daily=pd.read_csv(root/'holdout/backtests'/selected/'daily.csv',index_col=0,parse_dates=True)
        b=(1+daily.bench).cumprod().to_numpy();peak=np.maximum.accumulate(np.r_[1.,b])[1:]
        benchmark_dd=float((b/peak-1).min())
        holdout_verdict=bool(winner.net_excess>0 and winner.max_drawdown>=benchmark_dd)
        lines += ['',f'锁定候选：**{LABELS[selected]}**。2026截至数据末日：净收益{winner.total_return:.2%}，基准{winner.benchmark_return:.2%}，净超额{winner.net_excess:.2%}，最大回撤{winner.max_drawdown:.2%}（基准{benchmark_dd:.2%}）。',
                  f"2026固定条件：{'通过，仅作为短期候选' if holdout_verdict else '未通过，不升级为可用交易因子'}。不足一年的样本不是充分稳定性验证。"]
        fig,ax=plt.subplots(figsize=(12,5))
        for i,name in enumerate([selected,'price_trend','low_volatility','low_residual_risk']):
            d=pd.read_csv(root/'holdout/backtests'/name/'daily.csv',index_col=0,parse_dates=True)
            ax.plot(d.net_equity_index,label=LABELS[name],linewidth=1.6)
        ax.plot((1+d.bench).cumprod(),label='沪深300基准',color='#444',linestyle='--')
        ax.set_title('锁定选择后，首次检查2026：不按结果修改参数',loc='left',fontsize=16)
        ax.set_ylabel('扣费净值，起点＝1');ax.legend();fig.tight_layout()
        fig.savefig(figures/'03_holdout.png',dpi=165);plt.close(fig)
    else:
        lines += ['','没有候选通过全部开发条件。**2026仍封存，未读取绩效，也未挑一个失败版本消耗该检验期。**']
    lines += ['','真实成交价格、次日时序、持仓有效估值与扣费复合已核对；缺价持仓统计逐版本保留，不把沿用存量价格当作完整真实报价。',
              '新增因子尚未注册到工厂或网页。数据包价格口径、成分股、涨跌停与费用仍属于本地研究假设，不等同于实盘业务。',
              '逐条计算见development/calculation_snapshots.csv；共同评分、未来标签、目标、成交、持仓、费用与执行审计均保存。',
              '图表来自已经保存的数据，重做排版不会重新选择候选。','',
              '[残差动量研究](https://repub.eur.nl/pub/22252/ResidualMomentum-2011.pdf)与[中国个股动量研究](https://arxiv.org/abs/1910.13115)提供机制参考，未证明本项目具体公式。','']
    for image in sorted(figures.glob('*.png')):lines += [f'![{image.stem}](figures/{image.name})','']
    (root/'report.md').write_text('\n'.join(lines),encoding='utf-8')
    content="<html><meta charset='utf-8'><style>body{font-family:Microsoft YaHei,sans-serif;max-width:1200px;margin:30px auto;line-height:1.6}img{width:100%}pre{white-space:pre-wrap}</style><body>"
    content += ''.join(f"<img src='figures/{f.name}'>" for f in sorted(figures.glob('*.png')))
    content += '<pre>'+html.escape('\n'.join(l for l in lines if not l.startswith('![')))+'</pre></body></html>'
    (root/'report.html').write_text(content,encoding='utf-8')
    (root/'verdict.json').write_text(json.dumps({'selected':selected,'holdout_passed':holdout_verdict},indent=2),encoding='utf-8')
