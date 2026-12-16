import { Component, useState, useEffect, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Plus,
  LayoutDashboard,
  History,
  Orbit,
  Database,
  ChartNoAxesCombined,
  Search,
  RefreshCw,
  Menu,
  X,
  ChevronRight,
  ArrowLeft,
  FlaskConical,
  FileChartColumn,
  Layers,
  Activity,
  BookOpen,
} from 'lucide-react'
import { api, stamp, active, engines, useResource, type Route, type Data, type Go } from './core'
import { Composer, initial, reportKinds } from './composer'
import { Tools, NewComparison, Comparison, Task, Report, type Fill } from './tasks'
import { Experiment } from './experiment'
import { ErrorBox, Status, Modal, Pager } from './ui'
import './style.css'

type Entry = {
  title: string
  symbol: string
  status: string
  engine: string
  id: string
  date: string
  route: Route
}
const icons: Record<string, typeof History> = {
  tools: Database,
  trading: FileChartColumn,
  rd: FlaskConical,
  comparison: ChartNoAxesCombined,
  deepagents: BookOpen,
}
const isLive = (x: Entry) => active(x.status) || ['interrupted', 'paused'].includes(x.status)
function readRoute(): Route {
  const p = new URLSearchParams(location.search)
  return Object.fromEntries(
    [...p].filter(([k]) => ['run', 'task', 'id', 'report', 'ticker', 'page', 'comparison'].includes(k)),
  )
}
async function historyData(tickers: string[]) {
  const sources = await Promise.allSettled(
    [
      '/api/rd/runs',
      '/api/research/activity',
      '/api/comparisons',
      ...tickers.map((t) => '/api/etf/reports?ticker=' + t),
    ].map((url) => api<Data[]>(url)),
  )
  const rows: Entry[] = []
  sources.forEach((source, i) => {
    if (source.status !== 'fulfilled') return
    for (const r of source.value) {
      const id = r.id,
        date = stamp(r.created_at)
      if (!i) {
        const at = id.replace(/^(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d).*$/, '$1-$2-$3T$4:$5:$6Z')
        rows.push({
          engine: 'rd',
          id,
          date: stamp(at),
          route: { run: r.mode + '/' + id },
          title: r.question || '量化研究',
          symbol: r.ticker || r.market || '',
          status: r.status === 'running' && !r.can_stop ? 'inactive' : r.status,
        })
      } else if (i === 1)
        rows.push({
          engine: r.engine,
          id,
          date,
          route: { task: r.engine, id },
          title: r.plan?.question || 'ETF 研究任务',
          status: r.status,
          symbol: r.plan?.symbol || r.ticker || '',
        })
      else if (i === 2)
        rows.push({
          engine: 'comparison',
          id,
          date,
          route: { comparison: id },
          title: r.variants.length + ' 个因子 · ' + r.start + ' 至 ' + r.end,
          status: 'completed',
          symbol: '',
        })
      else
        rows.push({
          engine: 'trading',
          id,
          date,
          route: { report: id, ticker: r.ticker },
          title: (reportKinds[r.mode] || r.mode) + ' · ' + r.as_of.slice(0, 10),
          status: 'completed',
          symbol: r.ticker,
        })
    }
  })
  rows.sort((a, b) => Number(isLive(b)) - Number(isLive(a)) || b.date.localeCompare(a.date))
  return { rows, partial: sources.some((x) => x.status === 'rejected') }
}
function Records({
  rows,
  go,
  refresh,
  home,
  live,
}: {
  rows: Entry[]
  go: Go
  refresh: () => void
  home: boolean
  live: boolean
}) {
  const [type, set] = useState(''),
    [search, find] = useState(''),
    [page, move] = useState(0)
  const filtered = rows.filter(
    (x) =>
      (!live || isLive(x)) &&
      (!type || x.engine === type) &&
      [x.title, x.id, x.symbol, x.date].join(' ').toLowerCase().includes(search.trim().toLowerCase()),
  )
  const size = home ? 6 : 14,
    count = Math.ceil(filtered.length / size),
    p = Math.max(0, Math.min(count - 1, page))
  return (
    <section className="records">
      <div className="between section-head">
        <h2>
          {home ? '最近研究' : live ? '进行中' : '研究记录'} <small>{filtered.length}</small>
        </h2>
        <div className="flex">
          <label className="search">
            <Search />
            <input
              placeholder="搜索标的、问题或日期"
              value={search}
              onChange={(e) => {
                find(e.target.value)
                move(0)
              }}
            />
          </label>
          <button className="icon" aria-label="刷新研究记录" onClick={refresh}>
            <RefreshCw />
          </button>
        </div>
      </div>
      <nav className="tabs">
        {Object.entries({ '': '全部', ...engines }).map(([k, v]) => (
          <button
            key={k}
            aria-pressed={type === k}
            onClick={() => {
              set(k)
              move(0)
            }}
          >
            {v}
          </button>
        ))}
      </nav>
      <div className="list">
        {!filtered.length && <p>当前没有匹配的记录。</p>}
        {filtered.slice(p * size, p * size + size).map((row) => {
          const Icon = icons[row.engine] || Layers
          return (
            <button
              className="record"
              key={JSON.stringify(row.route)}
              onClick={() => go(row.route)}
              title={row.title}
            >
              <i className={'tool-icon ' + row.engine}>
                <Icon />
              </i>
              <div>
                <b>
                  {row.symbol && !row.title.includes(row.symbol.replace(/^(SH|SZ)/, ''))
                    ? row.symbol + ' · '
                    : ''}
                  {row.title}
                </b>
                <small>
                  {engines[row.engine]}　{row.date}
                </small>
              </div>
              <Status value={row.status} />
              <ChevronRight />
            </button>
          )
        })}
      </div>
      <Pager page={p} count={count} change={move} />
    </section>
  )
}
class Boundary extends Component<{ children: ReactNode }, { error: string }> {
  state = { error: '' }
  static getDerivedStateFromError(e: Error) {
    return { error: e.message }
  }
  render() {
    return this.state.error ? (
      <ErrorBox error={this.state.error} retry={() => this.setState({ error: '' })} />
    ) : (
      this.props.children
    )
  }
}
function App() {
  const [route, change] = useState(readRoute)
  const [dialog, show] = useState(''),
    [rail, toggle] = useState(false)
  const [draft, save] = useState(() => initial())
  const resources = useResource('workspace', async () => {
    const result = await Promise.allSettled(
      ['/api/research/market', '/api/etf/options', '/api/tools', '/api/meta'].map((url) => api(url)),
    )
    const [market, options, tools, meta]: Data[] = result.map((r) => (r.status === 'fulfilled' ? r.value : {}))
    return {
      market: market.series || {},
      options,
      tools: tools.tools || [],
      meta,
      partial: result.some((r) => r.status === 'rejected'),
    }
  })
  const { market, options, tools, meta } = resources.data || {
    market: {},
    options: {} as Data,
    tools: [],
    meta: undefined,
  }
  const codes = Object.keys(market).length ? Object.keys(market) : options.tickers || []
  const records = useResource(
    'records:' + codes.join(','),
    () => historyData(codes),
    (h) => h.rows.some(isLive),
  )
  const rows = records.data?.rows || []
  useEffect(() => {
    if (options.default_day) save((d) => (d.question ? d : initial(options.default_day)))
  }, [options.default_day])
  useEffect(() => {
    function pop() {
      change(readRoute())
      show('')
      toggle(false)
    }
    window.addEventListener('popstate', pop)
    return () => window.removeEventListener('popstate', pop)
  }, [])
  const go: Go = (r) => {
    const params = new URLSearchParams(r).toString()
    history.pushState(null, '', params ? '/?' + params : '/')
    change(r)
    show('')
    toggle(false)
    window.scrollTo(0, 0)
    records.refresh()
  }
  const fill: Fill = (d) => {
    save(d)
    go({})
  }
  const page = route.page || 'work'
  const detail = route.run || route.report || route.comparison || route.task
  const recent = rows
    .filter((v, i, a) => a.findIndex((x) => x.title === v.title && v.symbol === x.symbol) === i)
    .slice(0, 4)
  const heading = route.run
    ? '因子实验'
    : route.report
      ? 'ETF 报告'
      : route.task
        ? engines[route.task]
        : route.comparison
          ? '因子对比'
          : page === 'work'
            ? '研究工作台'
            : page === 'live'
              ? '进行中'
              : '研究记录'
  return (
    <>
      {rail && <button className="veil" aria-label="关闭菜单" onClick={() => toggle(false)} />}
      <aside className={rail ? 'rail open' : 'rail'}>
        <a className="brand" href="/">
          <span>
            <Orbit />
          </span>
          Quantumn
        </a>
        <button className="create" onClick={() => fill(initial(options.default_day))}>
          <Plus />
          新建研究
        </button>
        <nav>
          {(
            [
              ['work', '工作台', LayoutDashboard],
              ['library', '研究记录', History],
              ['live', '进行中', Activity],
            ] as const
          ).map(([key, title, Icon]) => (
            <button
              key={key}
              aria-pressed={!detail && key === page}
              onClick={() => go(key === 'work' ? {} : { page: key })}
            >
              <Icon />
              {title}
              {key === 'live' && <small>{rows.filter(isLive).length}</small>}
            </button>
          ))}
        </nav>
        <div className="recent">
          <small>近期研究</small>
          {recent.map((x) => {
            const Icon = icons[x.engine] || Layers
            return (
              <button key={JSON.stringify(x.route)} title={x.title} onClick={() => go(x.route)}>
                <Icon />
                <span>{x.title}</span>
              </button>
            )
          })}
        </div>
        <footer>
          <button onClick={() => show('tools')}>
            <Database />
            数据与工具
          </button>
          <button onClick={() => show('compare')}>
            <ChartNoAxesCombined />
            因子对比
          </button>
        </footer>
      </aside>
      <main>
        <header className="between mast">
          <div className="flex">
            <button className="icon menu" aria-label="菜单" onClick={() => toggle(!rail)}>
              {rail ? <X /> : <Menu />}
            </button>
            {detail && !route.run && (
              <button className="icon" aria-label="返回记录" onClick={() => go({ page: 'library' })}>
                <ArrowLeft />
              </button>
            )}
            <h1>{heading}</h1>
          </div>
          <div className="flex">
            <small>
              {new Date().toLocaleDateString('zh-CN', {
                timeZone: 'Asia/Shanghai',
                month: 'long',
                day: 'numeric',
                weekday: 'long',
              })}
            </small>
            <span className="local">本地工作区</span>
          </div>
        </header>
        <Boundary key={JSON.stringify(route)}>
          {route.run ? (
            <Experiment path={route.run} go={go} refresh={records.refresh} />
          ) : route.report ? (
            <Report id={route.report} ticker={route.ticker || ''} />
          ) : route.comparison ? (
            <Comparison id={route.comparison} create={() => show('compare')} />
          ) : route.task ? (
            <Task engine={route.task} id={route.id || ''} go={go} fill={fill} />
          ) : (
            <>
              <ErrorBox
                error={resources.error || (resources.data?.partial ? '部分工作区配置暂不可用' : '')}
                retry={resources.refresh}
              />
              {page === 'work' && <Composer draft={draft} save={save} tools={tools} go={go} market={market} />}
              <ErrorBox
                error={records.error || (records.data?.partial ? '部分历史记录未加载' : '')}
                retry={records.refresh}
              />
              <Records
                rows={rows}
                key={page}
                home={page === 'work'}
                live={page === 'live'}
                go={go}
                refresh={records.refresh}
              />
            </>
          )}
        </Boundary>
      </main>
      {dialog && (
        <Modal title={dialog === 'tools' ? '数据与工具' : '新建因子对比'} close={() => show('')}>
          {dialog === 'tools' ? (
            <Tools tools={tools} fill={fill} options={options} go={go} />
          ) : (
            <NewComparison go={go} meta={meta} />
          )}
        </Modal>
      )}
    </>
  )
}
createRoot(document.getElementById('root')!).render(<App />)
