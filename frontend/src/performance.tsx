import { useEffect, useRef, useState } from 'react'
import * as echarts from 'echarts/core'
import { LineChart, BarChart } from 'echarts/charts'
import { DataZoomComponent, LegendComponent, TooltipComponent, GridComponent } from 'echarts/components'
import { SVGRenderer } from 'echarts/renderers'
import './performance.css'
export type { Chart, Book, Day }

echarts.use([
  LineChart,
  BarChart,
  GridComponent,
  LegendComponent,
  TooltipComponent,
  DataZoomComponent,
  SVGRenderer,
])
type Chart = {
  id: string
  workspace?: string
  title: string
  note: string
  unit: string
  axis: string
  bars?: boolean
  numericX?: boolean
  series: { name: string; color: string }[]
  rows: { x: string | number; y: (number | null)[] }[]
}
type Summary = { name: string; initial: number; net: number; draw: number; cost: number; end: number }
type Day = {
  exposure?: number[]
  turnover?: number[]
  date: string
  equity: number[]
  cost: number[]
  changed: boolean
  orders: number[]
  score: number
  gap: number
  label: number
  signal: boolean | null
  trades: Record<string, number>[]
}
type Book = {
  initial: number[]
  id: string
  phase: string
  error?: string
  kind: string
  days: Day[]
  summary: Summary[]
  changed: number
  charts: Chart[]
}
export type Report = { books: Book[]; charts: Chart[]; recorders: number }
const phases: Record<string, string> = { valid: '开发验证期', test: '评估期', frozen: '冻结后评估期' }
const num = (v: number, n = 2) =>
  Number.isFinite(v) ? v.toLocaleString('zh-CN', { minimumFractionDigits: n, maximumFractionDigits: n }) : '—'
const pct = (v: number) => num(v, 3) + '%'
const delta = (v: number) => (v > 0 ? '+' : '') + num(v, 3)
function Plot({ chart: c }: { chart: Chart }) {
  const host = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = host.current!
    const chart = echarts.init(el, undefined, { renderer: 'svg' })
    const small = el.clientWidth < 520
    chart.setOption({
      animation: false,
      color: c.series.map((s) => s.color),
      textStyle: { fontFamily: 'system-ui, sans-serif' },
      grid: { left: 8, right: 16, top: small ? 75 : 56, bottom: 56, containLabel: true },
      legend: { left: 2, top: 8, itemWidth: 16, itemHeight: 8, itemGap: 18, textStyle: { color: '#4c5873' } },
      tooltip: {
        trigger: 'axis',
        confine: true,
        renderMode: 'richText',
        axisPointer: { type: 'line' },
        valueFormatter: (v: number) => (v == null ? '—' : num(v, c.unit === ' 元' ? 2 : 5) + c.unit),
      },
      xAxis: {
        type: 'category',
        data: c.rows.map((r) => String(r.x)),
        boundaryGap: !!c.bars,
        axisTick: { show: false },
        axisLine: { lineStyle: { color: '#d7dfe9' } },
        axisLabel: { color: '#66728b', hideOverlap: true },
      },
      yAxis: {
        type: 'value',
        scale: !c.bars,
        splitNumber: 5,
        axisLabel: { color: '#66728b', hideOverlap: true },
        splitLine: { lineStyle: { color: '#e6eaf4', type: 'dashed' } },
      },
      dataZoom: [
        { type: 'inside', zoomOnMouseWheel: 'ctrl', moveOnMouseMove: true },
        {
          type: 'slider',
          bottom: 5,
          height: 21,
          showDetail: false,
          borderColor: 'transparent',
          fillerColor: '#6351db20',
        },
      ],
      series: c.series.map((s, i) => ({
        name: s.name,
        type: c.bars ? 'bar' : 'line',
        data: c.rows.map((r) => r.y[i]),
        showSymbol: c.rows.length === 1,
        symbolSize: 6,
        lineStyle: { width: i === 1 ? 2.6 : 1.9, type: i === 2 ? 'dashed' : 'solid' },
        barMaxWidth: 16,
        emphasis: { focus: 'series' },
      })),
    })
    const observer = new ResizeObserver(() => {
      if (el.clientWidth) chart.resize()
    })
    observer.observe(el)
    return () => {
      observer.disconnect()
      chart.dispose()
    }
  }, [c])
  return (
    <section className="perf-plot">
      <header>
        <h4>{c.title}</h4>
        <span>
          {c.axis} · {c.unit.trim() || '数值'}
        </span>
      </header>
      <p>{c.note}</p>
      <div className="perf-canvas" role="img" aria-label={c.title + '，详细读数见图表数据'} ref={host} />
      <details>
        <summary>图表数据 · {c.rows.length} 行</summary>
        <div className="perf-scroll">
          <table>
            <thead>
              <tr>
                <th>{c.axis}</th>
                {c.series.map((s) => (
                  <th key={s.name}>{s.name}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {c.rows.map((r) => (
                <tr key={r.x}>
                  <td>{r.x}</td>
                  {r.y.map((v, i) => (
                    <td key={i}>{v ?? '—'}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </section>
  )
}

function Account({ book }: { book: Book }) {
  const [base, model, high] = book.summary
  const diff = model.net - base.net
  return (
    <>
      <div className="perf-kpi">
        <div>
          <span>模型扣费收益</span>
          <b>{pct(model.net)}</b>
        </div>
        <div>
          <span>相对原组合 · 百分点</span>
          <b>{delta(diff)}</b>
        </div>
        <div>
          <span>模型最大回撤</span>
          <b>{pct(Math.abs(model.draw))}</b>
        </div>
        <div>
          <span>模型费用含滑点 · 元</span>
          <b>{num(model.cost)}</b>
        </div>
      </div>
      <div className="perf-scroll">
        <table aria-label="账户对照">
          <thead>
            <tr>
              <th>账户</th>
              <th>期初权益</th>
              <th>期末权益</th>
              <th>扣费收益</th>
              <th>最大回撤</th>
              <th>费用含滑点</th>
            </tr>
          </thead>
          <tbody>
            {book.summary.map((r, i) => (
              <tr key={r.name} className={i === 1 ? 'perf-highlight' : ''}>
                <td>{r.name}</td>
                <td>{num(r.initial)}</td>
                <td>{num(r.end)}</td>
                <td>{pct(r.net)}</td>
                <td>{pct(Math.abs(r.draw))}</td>
                <td>{num(r.cost)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="perf-note">
        {high
          ? '相对逢高开减仓 ' + delta(model.net - high.net) + ' 个百分点，机动仓实际成交量'
          : '相对原组合，各标的净成交数量'}
        有差异的交易日为 {book.changed} / {book.days.length} 天。
      </p>
    </>
  )
}

function Orders({ book }: { book: Book }) {
  const [only, setOnly] = useState(book.changed > 0)
  const auction = book.kind === 'auction'
  const rows = book.days.filter((d) => !only || d.changed)
  const description = (items: Record<string, number>) =>
    Object.entries(items)
      .map(([k, v]) => k + ' ' + (v > 0 ? '+' : '') + v)
      .join(' · ') || '—'
  return (
    <section className="perf-orders">
      <header>
        <h4>逐日成交对照</h4>
        <label>
          <input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> 仅看差异日
        </label>
      </header>
      <p>
        {auction
          ? '额外成交单位为份，负数代表卖出。后段收益取约 09:35 至收盘，未扣费。'
          : '按证券列出每日净成交份额，正数买入，负数卖出。'}
        费用为模型账户当日合计。
      </p>
      {!rows.length ? (
        <p>这段记录没有成交数量差异。</p>
      ) : (
        <div className="perf-scroll">
          <table>
            <thead>
              <tr>
                <th>交易日</th>
                {(auction
                  ? ['开盘缺口', '预测分数', '后段收益', '模型减仓', '逢高开减仓']
                  : ['原组合', '模型策略']
                ).map((t) => (
                  <th key={t}>{t}</th>
                ))}
                <th>费用（元）</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((d) => (
                <tr key={d.date} className={d.changed ? 'perf-highlight' : ''}>
                  <td>{d.date}</td>
                  {auction ? (
                    <>
                      <td>{pct(d.gap * 100)}</td>
                      <td>{num(d.score, 5)}</td>
                      <td>{pct(d.label * 100)}</td>
                      <td>
                        {d.orders[1]}
                        {d.signal === true && !d.orders[1] ? '（未成交）' : ''}
                      </td>
                      <td>{d.orders[2]}</td>
                    </>
                  ) : (
                    d.trades.map((t, i) => <td key={i}>{description(t)}</td>)
                  )}
                  <td>{num(d.cost[1])}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

export function Performance({ report, review }: { report: Report; review: boolean }) {
  const [workspace, setWorkspace] = useState('')
  const [metric, setMetric] = useState('')
  const book = report.books.find((b) => b.id === workspace) ?? report.books[0]
  const valid = book?.summary?.length > 0
  const charts = [
    ...(book?.charts || []),
    ...report.charts.filter((c) => !book || !c.workspace || c.workspace === book.id),
  ]
  const chart = charts.find((c) => c.id === metric) ?? charts[0]
  if (review && !book) return null
  return (
    <div className="performance">
      <header>
        <h3>{review ? '账本核算' : '训练与回测'}</h3>
        {book && (
          <select
            aria-label="选择回测账户记录"
            value={book.id}
            onChange={(e) => {
              setWorkspace(e.target.value)
              setMetric('')
            }}
          >
            {report.books.map((b) => (
              <option value={b.id} key={b.id}>
                {phases[b.phase] || b.phase} · {b.id.slice(0, 8)}
              </option>
            ))}
          </select>
        )}
      </header>
      {book?.error && <p className="perf-note">{book.error}</p>}
      {valid && (
        <>
          <p>
            {book.days[0].date} — {book.days.at(-1)?.date} · {book.days.length} 个交易日 · 权益和费用单位为元
          </p>
          <Account book={book} />
        </>
      )}
      {!review && (
        <>
          {!valid && !book?.error && (
            <p className="perf-note">尚无可核算的账户记录。样本统计和训练指标不能代表策略收益。</p>
          )}
          {chart && (
            <>
              <nav aria-label="研究指标">
                {charts.map((c) => (
                  <button key={c.id} aria-pressed={chart.id === c.id} onClick={() => setMetric(c.id)}>
                    {c.title}
                    {c.numericX && charts.filter((v) => v.title === c.title).length > 1
                      ? ' · ' + c.id.slice(0, 6)
                      : ''}
                  </button>
                ))}
              </nav>
              <Plot chart={chart} />
            </>
          )}
          {!charts.some((c) => c.numericX) && (
            <p>{report.recorders ? '当前记录没有逐步训练指标。' : '暂未收到训练记录。'}</p>
          )}
          {valid && <Orders key={book.id} book={book} />}
        </>
      )}
    </div>
  )
}
