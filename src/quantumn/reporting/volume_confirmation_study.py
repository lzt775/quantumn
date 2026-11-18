"""Render saved price-volume prediction diagnostics without altering scores."""
import html
import json
from pathlib import Path

import numpy as np
import pandas as pd


LABELS={'volume_confirmation':'量价同向','price_trend':'60日价格趋势','low_residual_risk':'60日低残差风险',
        'market_adjusted_strength':'60日市场调整强势','low_volatility':'20日低波动',
        'volume_weighted_reversal':'已有量价反转','stable_strength':'原稳定强势'}


def write_report(root:Path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter
    plt.rcParams['font.sans-serif']=['Microsoft YaHei','SimHei','DejaVu Sans']
    plt.rcParams['axes.unicode_minus']=False
    summary=json.loads((root/'summary.json').read_text(encoding='utf-8'))
    gate=json.loads((root/'development_gate.json').read_text(encoding='utf-8'))
    p=pd.read_csv(root/'development/predictive.csv',dtype={'period':str})
    ci=pd.read_csv(root/'development/uncertainty.csv')
    annual=p.loc[p.factor.eq('volume_confirmation')&p.horizon.eq(20)&p.period.str.fullmatch(r'\d{4}')].set_index('period')
    fig,axes=plt.subplots(2,2,figsize=(14,9),layout='constrained')
    ic=ci.loc[ci.metric.eq('rank_ic')].set_index('factor').reindex(LABELS)
    x=np.arange(len(ic))
    axes[0,0].barh(x,ic['mean'],color=['#2563eb']+['#64748b']*6)
    axes[0,0].errorbar(ic['mean'],x,xerr=np.vstack([ic['mean']-ic.ci_low,ic.ci_high-ic['mean']]),fmt='none',ecolor='#111',capsize=3)
    axes[0,0].set_yticks(x,list(LABELS.values()));axes[0,0].invert_yaxis()
    axes[0,0].axvline(0,color='gray',linewidth=.8);axes[0,0].set_title('20日预测排序：平均IC及95%区间')
    axes[0,1].bar(annual.index,annual.mean_rank_ic,color=np.where(annual.mean_rank_ic>0,'#2563eb','#dc2626'))
    axes[0,1].axhline(0,color='gray',linewidth=.8);axes[0,1].set_title('量价同向：逐年20日IC（完整年份内标签）')
    d=p.loc[p.factor.eq('volume_confirmation')&p.period.eq('all')&p.horizon.eq(20)].iloc[0]
    group=[d[f'group_{i}_mean_return'] for i in range(1,6)]
    axes[1,0].bar(['最低','较低','中间','较高','最高'],group,color='#2563eb')
    axes[1,0].yaxis.set_major_formatter(PercentFormatter(1));axes[1,0].set_title('各评分组平均20日收益；未扣费，非账户收益')
    for color,phase,label in [('#2563eb','development','2018—2025'),('#d97706','recent','2026已见诊断')]:
        daily=pd.read_csv(root/phase/'evaluations/volume_confirmation/by_date.csv',parse_dates=['decision_date'])
        daily=daily.loc[daily.horizon.eq(20)]
        axes[1,1].plot(daily.decision_date,daily.rank_ic,'o-',markersize=3,color=color,label=label)
    axes[1,1].axhline(0,color='gray',linewidth=.8);axes[1,1].set_title('各月评分与未来收益排序的关系');axes[1,1].legend()
    fig.suptitle('固定一个价量假设；所有时期均为已见探索',fontsize=16)
    fig.savefig(root/'prediction_comparison.png',dpi=155);plt.close(fig)
    lines=['# 量价同向：固定假设检测','','用60日市场调整收益与相对过去20日几何均量的对数成交量计算相关性，跳过最近5日；高分假设后续较强。',
           '不改方向，不扫描窗口，不混合低波动评分。成交量不能识别主动买卖方向，不是主力资金流或真实换手率。',
           '**全部2018—2025和2026数据已见；这是探索，不是新的样本外验证。**','',
           '| 评分 | 平均20日IC | IC 95%区间 | 最高组−最低组平均20日收益 |',
           '| --- | ---: | --- | ---: |']
    for name,label in LABELS.items():
        row=p.loc[p.factor.eq(name)&p.period.eq('all')&p.horizon.eq(20)].iloc[0]
        c=ic.loc[name]
        lines.append(f'| {label} | {c["mean"]:.4f} | [{c.ci_low:.4f},{c.ci_high:.4f}] | {row.mean_high_minus_low:.2%} |')
    lines += ['','## 独立增量与条件检查','']
    for phase,record in [('2018—2025',summary['development']),('2026',summary['recent'])]:
        r=record['conditional_ic']
        lines.append(f'- {phase}：控制同窗口趋势、强势和低残差风险、20日低波动、已有量价反转及原稳定强势后，部分IC {r["mean"]:.4f}，95%区间[{r["ci_low"]:.4f},{r["ci_high"]:.4f}]；共同评分{record["common_scores"]:,}条，日期{record["score_dates"]}个。')
    for name,passed in gate['checks'].items():lines.append(f'- `{name}`：{"通过" if passed else "未通过"}。')
    lines += ['',f'**开发预测条件：{"通过，组合仍需检查" if gate["passed"] else "未通过，暂缓该方向的组合回测"}。**',
              '组间收益是未扣费标签均值；没有组合回测时不得当作策略账户收益。',
              '已见历史中的筛选偏差和多轮研究偏差仍存在，区间不是未来获利承诺。','',
              '原始评分、输入窗口、有效性、共同样本、未来标签、分组、逐年统计与独立二进制核对均保存。',
              '[经典成交量与收益序列研究](https://www.nber.org/papers/w4193)与[2026价量信号增量研究（v3）](https://arxiv.org/abs/2601.06499v3)仅提供机制参考；后者是美国样本预印本，并未验证本公式。',
              'Firecrawl全文检索返回的部分段落属于旧版本，未拿它们代表v3稳健性结论。','',
              '![预测诊断](prediction_comparison.png)']
    (root/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    content='<html><meta charset="utf-8"><style>body{font-family:Microsoft YaHei,sans-serif;max-width:1200px;margin:30px auto}img{width:100%}pre{white-space:pre-wrap;line-height:1.6}</style><body><img src="prediction_comparison.png"><pre>'
    content+=html.escape('\n'.join(l for l in lines if not l.startswith('![')))+'</pre></body></html>'
    (root/'report.html').write_text(content,encoding='utf-8')
