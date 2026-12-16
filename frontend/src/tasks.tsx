import { useEffect, useState } from 'react'
import { api, active, engines, message, esc, fmt, useResource, type Data, type Go } from './core'
import { initial, type Draft } from './composer'
import { Packet, Receipt } from './evidence'
import { Curve, Table, ReportText, ErrorBox, Pager, Raw, Status } from './ui'

export type Fill = (d: Draft) => void
export function Tools({ tools, fill, options, go }: { tools: Data[]; options: Data; fill: Fill; go: Go }) {
  const [id, set] = useState('daily')
  const t = tools.find((t) => t.id === id) || tools[0]
  const [q, save] = useState(() => initial(options.default_day))
  const [code, input] = useState<string>(),
    [busy, wait] = useState(false),
    [error, fail] = useState('')
  async function launch(mode: string) {
    wait(true)
    try {
      const job = await api('/api/etf/jobs', { mode, day: options.default_day || q.end })
      go({ task: 'trading', id: job.id })
    } catch (e) {
      fail(message(e))
      wait(false)
    }
  }
  return (
    <>
      <p>选好数据后可以先在工作台确认执行计划。</p>
      {t && (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            fill({
              ...q,
              mode: 'data',
              question: '查询 ' + (code ?? t.example) + ' ' + t.title,
              symbol: code ?? t.example,
              tools: [t.id],
            })
          }}
        >
          <div className="fields">
            <label>
              数据集
              <select
                value={t.id}
                onChange={(e) => {
                  set(e.target.value)
                  input(undefined)
                  save({ ...q, source: 'auto' })
                }}
              >
                {tools.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.title}
                  </option>
                ))}
              </select>
            </label>
            <label>
              证券代码
              <input value={code ?? t.example ?? ''} onChange={(e) => input(e.target.value)} />
            </label>
            <label>
              开始日期
              <input
                type="date"
                required
                value={q.start}
                onChange={(e) => save({ ...q, start: e.target.value })}
              />
            </label>
            <label>
              截止日期
              <input type="date" required value={q.end} onChange={(e) => save({ ...q, end: e.target.value })} />
            </label>
            <label>
              数据来源
              <select value={q.source} onChange={(e) => save({ ...q, source: e.target.value })}>
                <option value="auto">自动</option>
                {t.sources.map((s: string) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </label>
          </div>
          <p>{t.note}</p>
          <button className="primary">填入研究区</button>
        </form>
      )}
      <h3>ETF 数据维护</h3>
      <small>
        收盘 {options.market_day || '—'} · 分钟数据 {options.minute_day || '—'} · 待补{' '}
        {options.missing_dates?.length ?? '—'} 日
      </small>
      <div className="flex">
        <button disabled={busy} onClick={() => launch('sync')}>
          同步收盘行情
        </button>
        <button disabled={busy} onClick={() => launch('products')}>
          提取基金季报
        </button>
      </div>
      <ErrorBox error={error} />
    </>
  )
}

export function NewComparison({ go, meta }: { go: Go; meta?: Data }) {
  const [d, set] = useState<Data>(meta?.defaults || {})
  const [busy, wait] = useState(false),
    [error, fail] = useState('')
  if (!meta?.defaults) return <p>本地因子配置尚不可用。</p>
  const variants: Data[] = d.variants
  function change(i: number, v: Data) {
    set({ ...d, variants: variants.map((row, k) => (k === i ? v : row)) })
  }
  return (
    <form
      onSubmit={async (e) => {
        e.preventDefault()
        wait(true)
        try {
          const { start, end, evaluation_start } = d
          const job = await api('/api/jobs', { start, end, evaluation_start, variants })
          go({ task: 'comparison', id: job.id })
        } catch (err) {
          fail(message(err))
          wait(false)
        }
      }}
    >
      <p>
        {meta.data_min} 至 {meta.data_max} · 在同一股票池下比较 2 至 8 个方案
      </p>
      <div className="fields">
        {Object.entries({ start: '起始日', end: '结束日', evaluation_start: '检验起点' }).map(([k, label]) => (
          <label key={k}>
            {label}
            <input required type="date" value={d[k]} onChange={(e) => set({ ...d, [k]: e.target.value })} />
          </label>
        ))}
      </div>
      <h3>因子与回看窗口</h3>
      {variants.map((v, i) => (
        <div key={i} className="variant">
          <select
            aria-label="因子"
            value={v.factor}
            onChange={(e) =>
              change(i, { factor: e.target.value, window: meta.factors[e.target.selectedIndex].default_window })
            }
          >
            {meta.factors.map((f: Data) => (
              <option key={f.name} value={f.name}>
                {f.label}
              </option>
            ))}
          </select>
          <input
            aria-label="回看窗口"
            type="number"
            required
            min={2}
            max={252}
            value={v.window}
            onChange={(e) => change(i, { ...v, window: Number(e.target.value) })}
          />
          <button
            type="button"
            disabled={variants.length <= 2}
            onClick={() => set({ ...d, variants: variants.filter((_, k) => i !== k) })}
          >
            移除
          </button>
        </div>
      ))}
      <ErrorBox error={error} />
      <footer>
        <button
          type="button"
          disabled={variants.length >= 8}
          onClick={() =>
            set({
              ...d,
              variants: [...variants, { factor: meta.factors[0].name, window: meta.factors[0].default_window }],
            })
          }
        >
          添加方案
        </button>
        <button className="primary" disabled={busy}>
          开始对比
        </button>
      </footer>
    </form>
  )
}

function LazyReceipt({ url, id }: { url: string; id: string }) {
  const [open, set] = useState(false)
  const { data, error, refresh } = useResource(url + open, async () => (open ? api(url) : undefined))
  return (
    <details onToggle={(e) => set(e.currentTarget.open)}>
      <summary>
        {id} · {data?.dataset_title || data?.tool || '查看数据'}
      </summary>
      <ErrorBox error={error} retry={refresh} />
      {data && <Packet packet={data} />}
    </details>
  )
}
export function Task({ engine, id, go, fill }: { engine: string; id: string; go: Go; fill: Fill }) {
  const deep = engine === 'deepagents'
  const url = (deep ? '/api/investigations/' : '/api/jobs/') + esc(id)
  const {
    data: task,
    error,
    refresh,
  } = useResource(
    url,
    () =>
      api(url).catch((e) => (engine === 'tools' ? api('/api/research/archive/' + esc(id)) : Promise.reject(e))),
    (t) => active(t.status),
  )
  const [busy, wait] = useState(false),
    [failure, fail] = useState('')
  const r = task?.result || {},
    s = task?.status
  useEffect(() => {
    if (s !== 'completed') return
    if (engine === 'comparison' && task?.comparison_id) go({ comparison: task.comparison_id })
    else if (r.ids?.length && r.ticker) go({ ticker: r.ticker, report: r.ids[0] })
  }, [s, r.ids?.[0], task?.comparison_id])
  async function act(action: string) {
    wait(true)
    fail('')
    try {
      await api(url + '/' + action, {})
      refresh()
    } catch (e) {
      fail(message(e))
    } finally {
      wait(false)
    }
  }
  return (
    <section className="sheet">
      <div className="between">
        <h2>
          {engines[engine]} <Status value={s || 'queued'} />
        </h2>
        <div className="flex">
          {['running', 'queued'].includes(s) && (
            <button disabled={busy} onClick={() => act(deep ? 'pause' : 'stop')}>
              {deep ? '暂停' : '中断任务'}
            </button>
          )}
          {deep && ['paused', 'interrupted'].includes(s) && (
            <button disabled={busy} onClick={() => act('resume')}>
              继续调研
            </button>
          )}
          <button onClick={refresh}>刷新</button>
        </div>
      </div>
      <ErrorBox error={failure || error || task?.error} retry={refresh} />
      <h3>{task?.request?.question || task?.plan?.question || task?.ticker}</h3>
      {r.message && <p>{r.message}</p>}
      {active(s) && <p className="note">{task?.stage || task?.progress?.action?.join(' · ') || '正在执行…'}</p>}
      {(r.todos || task?.progress?.todos || []).map((t: Data, i: number) => (
        <p key={i}>
          {t.status === 'completed' ? '✓' : t.status === 'in_progress' ? '●' : '○'}　{t.content}
        </p>
      ))}
      {r.report && <ReportText text={r.report} />}
      {(r.receipts || task?.progress?.receipts || []).map((k: string) => (
        <LazyReceipt key={k} id={k} url={url + '/receipts/' + esc(k)} />
      ))}
      {r.findings?.map((f: string, i: number) => (
        <p className="note" key={i}>
          {f}
        </p>
      ))}
      {r.evidence?.map((p: Data, i: number) => (
        <Receipt
          key={i}
          title={[p.symbol, p.dataset_title || p.tool, (p.count ?? p.rows?.length ?? 0) + ' 条'].join(' · ')}
          packet={p}
          repeat={(p) =>
            fill({
              ...initial(),
              question: '查询 ' + p.symbol + ' ' + (p.dataset_title || p.tool),
              symbol: p.symbol,
              mode: 'data',
              tools: [p.tool],
              start: p.window[0],
              end: p.window[1],
            })
          }
        />
      ))}
      {task && !active(s) && <Raw value={task} title="完整任务记录" />}
    </section>
  )
}

export function Report({ ticker, id }: { ticker: string; id: string }) {
  const base = '/api/etf/reports/' + esc(ticker) + '/' + esc(id) + '/'
  const { data, error, refresh } = useResource(base, async () => {
    const r = await fetch(base + 'preview')
    if (!r.ok) throw Error('无法读取报告')
    return r.text()
  })
  return (
    <section className="sheet">
      <div className="between">
        <h2>{ticker} · 研究报告</h2>
        <div className="flex">
          <a download href={base + 'markdown'}>
            下载报告
          </a>
          <a download href={base + 'json'}>
            完整记录
          </a>
        </div>
      </div>
      <ErrorBox error={error} retry={refresh} />
      {data ? (
        <ReportText text={data.replaceAll('](完整记录.json)', '](' + base + 'json)')} />
      ) : (
        !error && '正在读取报告…'
      )}
    </section>
  )
}

function CompareTable({ id, kind }: { id: string; kind: string }) {
  const [page, set] = useState(0)
  const path = '/api/runs/' + esc(id)
  const url = path + '/tables/' + kind + '?limit=50&offset=' + page * 50
  const { data, error, refresh } = useResource(url, () => api(url))
  return (
    <>
      <ErrorBox error={error} retry={refresh} />
      {data && (
        <>
          <Table rows={data.rows} />
          <div className="between">
            <a download href={path + '/download/' + kind}>
              下载 CSV · {data.total} 行
            </a>
            <Pager page={page} count={Math.ceil(data.total / 50)} change={set} />
          </div>
        </>
      )}
    </>
  )
}
export function Comparison({ id, create }: { id: string; create: () => void }) {
  const url = '/api/comparisons/' + esc(id)
  const { data, error, refresh } = useResource(url, () => api(url))
  const [period, choose] = useState(''),
    [idx, pick] = useState(0),
    [kind, show] = useState('trades'),
    [field, draw] = useState('equity')
  if (!data) return error ? <ErrorBox error={error} retry={refresh} /> : <p>正在加载对比…</p>
  const periods = Array.from(new Set<string>(data.table.map((r: Data) => r.period))),
    run = data.runs[idx]
  const pct = (x: number) => (Number.isFinite(x) ? fmt(x * 100) + '%' : '—')
  return (
    <section className="sheet">
      <div className="between">
        <h2>因子对比</h2>
        <button onClick={create}>新建对比</button>
      </div>
      <div className="tabs">
        {periods.map((p) => (
          <button key={p} aria-pressed={(period || periods[0]) === p} onClick={() => choose(p)}>
            {({ all: '全区间', research: '研究段', evaluation: '检验段' } as Record<string, string>)[p] || p}
          </button>
        ))}
      </div>
      <Table
        rows={data.table
          .filter((r: Data) => r.period === (period || periods[0]))
          .map((r: Data) => ({
            方案: r.variant,
            净收益: pct(r.net_return),
            相对基准: pct(r.excess_return),
            最大回撤: pct(r.max_drawdown),
            换手: r.turnover,
            '费用（元）': r.cost_amount,
            警告: r.data_warnings,
          }))}
      />
      {run && (
        <>
          <h3>账户走势与成交明细</h3>
          <div className="fields">
            <label>
              方案
              <select value={idx} onChange={(e) => pick(Number(e.target.value))}>
                {data.runs.map((x: Data, i: number) => (
                  <option value={i} key={x.id}>
                    {x.summary.config.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              全区间走势
              <select value={field} onChange={(e) => draw(e.target.value)}>
                <option value="equity">净值</option>
                <option value="drawdown">回撤</option>
              </select>
            </label>
            <label>
              查看明细
              <select value={kind} onChange={(e) => show(e.target.value)}>
                {Object.entries({
                  trades: '模拟成交',
                  holdings: '每日持仓',
                  scores: '因子评分',
                  targets: '目标持仓',
                  daily: '逐日账户',
                  data_health: '数据异常',
                }).map(([k, v]) => (
                  <option value={k} key={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <Curve rows={run.series} field={field} title={field === 'equity' ? '净值' : '回撤'} />
          <CompareTable key={run.id + kind} id={run.id} kind={kind} />
        </>
      )}
    </section>
  )
}
