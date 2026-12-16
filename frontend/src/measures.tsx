import { Table, Raw } from './ui'
import { fmt } from './core'
type Spec = [string, string, number, string?, number?]
const reportMeasures: Record<string, Spec> = {
  IC: ['预测分数与收益的相关性', '', 4, '越接近 1，分数高时后续收益越倾向于更高；接近 0 表示线性关系较弱。'],
  ICIR: ['预测相关性的稳定程度', '', 3],
  'Rank IC': ['预测排名与收益排名的相关性', '', 4],
  'Rank ICIR': ['排名相关性的稳定程度', '', 3],
  portfolio_net_pct: ['模型组合扣费收益', '%', 3, '按整个组合计算，负数表示这段时间亏损。'],
  baseline_net_pct: ['原组合扣费收益', '%', 3, '沿用原来的仓位规则时，组合的区间收益。'],
  gain_pp: ['比原组合多赚多少', ' 个百分点', 3, '模型组合收益减去原组合收益。'],
  all_high_net_pct: ['逢高开减仓的扣费收益', '%', 3, '每逢高开就尝试减仓，使用相同资金和费用规则。'],
  gain_over_all_high_pp: ['比逢高开减仓多赚多少', ' 个百分点', 3, '数值为零表示两种做法的区间收益相同。'],
  max_drawdown_pct: ['模型组合最大回撤', '%', 3, '这段时间里，组合从高点跌到随后低点的最大跌幅。'],
  triggers: ['实际触发天数', ' 天', 0],
  cost_cny: ['模拟费用及滑点', ' 元', 2, '滑点是模拟成交价格相对参考价格的偏差成本。'],
}

function measureSpec(key: string, openingGap: boolean): Spec | null {
  if (Object.hasOwn(reportMeasures, key)) return reportMeasures[key]
  const match =
    /^1day\.excess_return_(with|without)_cost\.(annualized_return|max_drawdown|information_ratio|mean|std)$/.exec(
      key,
    )
  if (!match) return null
  const name = (
    {
      annualized_return: '年化超额收益',
      max_drawdown: '最大相对回撤',
      information_ratio: '超额收益信息比率',
      mean: '日均超额收益',
      std: '日超额收益标准差',
    } as Record<string, string>
  )[match[2]]
  const ratio = match[2] === 'information_ratio'
  const hint =
    openingGap && match[2] === 'max_drawdown'
      ? '按模型净值与原组合净值的比值计算，负号表示从高点向下回落。'
      : openingGap && match[2] === 'annualized_return'
        ? '把模型相对原组合的这段表现折算为一年。'
        : ''
  return [(match[1] === 'with' ? '扣费后' : '扣费前') + name, ratio ? '' : '%', 3, hint, ratio ? 1 : 100]
}

export function Measures({ text, auction }: { text: string; auction: boolean }) {
  if (!text) return null
  if (typeof text !== 'string') return <Raw value={text} title="完整回测指标" />
  const rows = text.split(/\r?\n/).flatMap((line) => {
    const row = /^\s*(.+?)\s+([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?|nan|[-+]?inf)\s*$/i.exec(line)
    if (!row) return []
    const [label, unit, digits, hint, m = 1] = measureSpec(row[1], auction) || [row[1], '', 5]
    const n = Number(row[2]) * m
    return [{ 指标: label, 数值: Number.isFinite(n) ? fmt(n, digits) + unit : '—', 含义: hint || '—' }]
  })
  return (
    <>
      {!!rows.length && (
        <details>
          <summary>指标释义与数值 · {rows.length} 项</summary>
          <Table rows={rows} />
        </details>
      )}
      <Raw title="完整回测指标" value={text} />
    </>
  )
}
