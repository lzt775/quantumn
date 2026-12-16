import type { Data } from './core'
import type { Report, Chart, Book, Day } from './performance'
function researchChartData(run: Data) {
  const charts: Chart[] = []
  const progress = run.progress || {}
  const ticks = ['#514de3', '#c46a19', '#118477']
  const series = (name: string, index: number) => ({ name, color: ticks[index % ticks.length] })
  const auction =
    run.archived_auction_check ||
    (run.research_rounds || [])
      .flatMap((r: Data) => r.trading_queries || [])
      .find((q: Data) => q.request?.tool === 'auction_segments' && !q.request.arguments?.day)?.result
  if (auction?.rows) {
    const rows = Object.entries<Data>(auction.rows)
      .filter(([, r]) => r.gap_pct > 0)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([x, r]) => ({ x, y: [r.before_pct, r.after_pct] }))
    if (rows.length)
      charts.push({
        id: 'auction',
        title: '高开日的两段收益',
        unit: '%',
        axis: '训练期交易日',
        bars: true,
        rows,
        note:
          (run.archived_auction_check ? '按归档重新核算' : '训练期行情') +
          ' · 每组柱代表一个高开日 · ' +
          rows.length +
          ' 日 · 标的毛收益，未含费用及仓位',
        series: [series('开盘 → 约 09:35', 0), series('约 09:35 → 收盘', 1)],
      })
  }
  for (const [workspace, ledger] of Object.entries(progress.accounts || {})) {
    if (progress.ledgers?.[workspace]?.days?.length) continue
    const phase = progress.account_phases?.[workspace]
    const test = phase === 'valid' ? run.periods?.valid : run.periods?.test
    const rows = Object.entries<number[]>(ledger as Record<string, number[]>)
      .filter(([date]) => !test || (test[0] <= date && date <= test[1]))
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([x, y]) => ({ x, y }))
    if (rows.length)
      charts.push({
        workspace,
        id: 'account-' + workspace,
        title: '组合权益',
        unit: '元',
        axis: '账户交易日',
        rows,
        note:
          (phase === 'valid'
            ? '开发验证期'
            : phase === 'frozen'
              ? '冻结后评估期'
              : test
                ? '评估期'
                : '归档交易日') +
          '扣费后账户权益 · 工作区 ' +
          workspace.slice(0, 8),
        series: ['原组合', '模型策略', '逢高开减仓'].slice(0, rows[0].y.length).map(series),
      })
  }
  for (const recorder of progress.recorders || []) {
    const groups = new Map<string, { name: string; points: Map<number, number> }[]>()
    for (const [key, points] of Object.entries(recorder.training_series || {})) {
      const parts = key.split(/[._-]/)
      const phase = parts.findIndex((p) => /^(train|valid|validation)$/i.test(p))
      if (phase < 0) continue
      const split = parts.splice(phase, 1)[0].toLowerCase()
      const metric = parts.join('.') || key
      if (!groups.has(metric)) groups.set(metric, [])
      groups
        .get(metric)!
        .push({ name: split === 'train' ? '训练集' : '验证集', points: new Map(points as [number, number][]) })
    }
    for (const [metric, curves] of groups) {
      const steps = [...new Set(curves.flatMap((c) => [...c.points.keys()]))].sort((a, b) => a - b)
      if (!steps.length) continue
      charts.push({
        workspace: recorder.workspace,
        id: recorder.id + '-' + metric,
        title: '训练与验证 · ' + metric,
        unit: '',
        axis: '训练步',
        numericX: true,
        note: (recorder.params?.['model.class'] || 'Qlib') + ' · 训练记录 ' + recorder.id.slice(0, 8),
        rows: steps.map((x) => ({ x, y: curves.map((c) => c.points.get(x) ?? null) })),
        series: curves.map((c, i) => series(c.name, i)),
      })
    }
  }
  const metrics = new Map<number, string>()
  for (const e of progress.events || [])
    if (e.kind === 'metrics' && typeof e.value === 'string') metrics.set(e.round, e.value)
  ;(run.experiments || []).forEach((e: Data, i: number) => {
    if (e.metrics) metrics.set(i + 1, e.metrics)
  })
  for (const [key, title, unit] of [
    ['gain_pp', '各轮相对原组合的收益差', '个百分点'],
    ['IC', '各轮信息系数 IC', ''],
  ]) {
    const rows = []
    for (const [n, value] of [...metrics].sort(([a], [b]) => a - b)) {
      const match = value.match(new RegExp('^\\s*' + key + '\\s+([-+.\\deE]+)\\s*$', 'm'))
      if (match && Number.isFinite(Number(match[1]))) rows.push({ x: n, y: [Number(match[1])] })
    }
    if (rows.length)
      charts.push({
        id: key,
        title,
        unit,
        axis: '研究轮次',
        bars: true,
        rows,
        note: '每个点对应一轮已记录的回测结果',
        series: [series(key, 0)],
      })
  }
  return charts
}

function accountCharts(workspace: string, ledger: Book) {
  const { initial, days, kind } = ledger
  const names = ['原组合', '模型策略', '逢高开减仓'].slice(0, initial.length)
  const colors = ['#7c8da8', '#5347de', '#c77616']
  const peaks = initial.slice(),
    costs = initial.map(() => 0)
  const minDraw = initial.map(() => 0)
  const values = days.map((day) => {
    const nav = day.equity.map((value, i) => value / initial[i])
    const draw = day.equity.map((value, i) => {
      peaks[i] = Math.max(peaks[i], value)
      const v = (value / peaks[i] - 1) * 100
      minDraw[i] = Math.min(minDraw[i], v)
      costs[i] += day.cost[i]
      return v
    })
    const excess = nav.map((v, i) => (nav[1] - v) * 100).filter((_, i) => i !== 1)
    return { ...day, nav, draw, excess, cumulative: costs.slice() }
  })
  const charts: Chart[] = []
  function add(
    key: keyof (typeof values)[number],
    title: string,
    unit: string,
    note: string,
    labels = names,
    inks = colors,
    bars = false,
  ) {
    charts.push({
      id: key + '-' + workspace,
      workspace,
      title,
      unit,
      note,
      bars,
      axis: '交易日',
      series: labels.map((name, i) => ({ name, color: inks[i] })),
      rows: values.map((v) => ({ x: v.date, y: v[key] as number[] })),
    })
  }
  add('nav', '累计净值', '', '期初权益归一为 1，曲线从首个交易日收盘起算，已扣费。')
  add(
    'excess',
    '收益差',
    ' 个百分点',
    '模型策略的累计扣费收益减去对照账户同期收益。',
    ['相对原组合', '相对逢高开减仓'].slice(0, initial.length - 1),
    [colors[1], colors[2]],
  )
  add('draw', '回撤', '%', '按各账户从期初起的历史最高权益计算。')
  add('cumulative', '累计费用', ' 元', '包含日常调仓和机动仓的手续费与滑点，已计入权益。')
  if (kind === 'daily') {
    add('exposure', '仓位', '%', '按日末现金占比计算组合持仓比例。')
    add('turnover', '换手', '%', '按模拟器交易日账本记录。', names, colors, true)
  } else {
    add('orders', '机动仓成交', ' 份', '仅显示额外成交，负数表示卖出。', names, colors, true)
  }
  add('equity', '账户权益', ' 元', '各账户每日收盘时的组合权益。')
  const summary = names.map((name, i) => ({
    name,
    initial: initial[i],
    net: (values.at(-1)!.nav[i] - 1) * 100,
    draw: minDraw[i],
    cost: costs[i],
    end: values.at(-1)!.equity[i],
  }))
  return { charts, summary, days, kind, changed: days.filter((x) => x.changed).length }
}

export function performanceData(run: Data): Report {
  const progress = run.progress || {}
  const books = Object.entries<Book>(progress.ledgers || {}).map(([id, book]) => ({
    id,
    phase: book.phase,
    error: book.error,
    ...(book.days?.length ? accountCharts(id, book) : {}),
  }))
  const order = (progress.recorders || []).map((r: Data) => r.workspace)
  books.sort(
    (a, b) =>
      Number(b.phase === 'frozen') - Number(a.phase === 'frozen') ||
      order.lastIndexOf(b.id) - order.lastIndexOf(a.id),
  )
  return {
    books: books as Book[],
    charts: researchChartData(run),
    recorders: (progress.recorders || []).length,
  }
}
