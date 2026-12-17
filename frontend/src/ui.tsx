import { useId, useState, useEffect, useRef, type ReactNode } from 'react'
import { ChevronLeft, ChevronRight, ExternalLink, X } from 'lucide-react'
import Markdown from 'react-markdown'
import gfm from 'remark-gfm'
import katex from 'katex'
import { formulaParts, analysisGroups, analysisItems } from './readers'
import { api, esc, labels, fmt, useResource, type Data } from './core'

export function Status({ value }: { value: string }) {
  return <span className={'pill ' + value}>{labels[value] || value}</span>
}
export function ErrorBox({ error, retry }: { error?: string; retry?: () => void }) {
  return error ? (
    <div role="alert" className="error">
      {error} {retry && <button onClick={retry}>重试</button>}
    </div>
  ) : null
}
export function Raw({ value, title = '原始记录' }: { value: unknown; title?: string }) {
  const [open, set] = useState(false)
  return (
    <details onToggle={(e) => set(e.currentTarget.open)}>
      <summary>{title}</summary>
      {open && <pre>{typeof value === 'string' ? value : JSON.stringify(value, null, 2)}</pre>}
    </details>
  )
}
export function Modal({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    ref.current?.showModal()
  }, [])
  return (
    <dialog ref={ref} onCancel={close} aria-label={title}>
      <header className="between">
        <h2>{title}</h2>
        <button className="icon" onClick={close} aria-label="关闭">
          <X />
        </button>
      </header>
      {children}
    </dialog>
  )
}
export function Spark({ values, color = 'var(--brand)' }: { values: number[]; color?: string }) {
  const id = useId()
  if (values.length < 2 || !values.every(Number.isFinite)) return null
  const low = Math.min(...values),
    range = Math.max(...values) - low || 1
  const path = values
    .map(
      (x, i) => (i ? 'L' : 'M') + ((i * 118) / (values.length - 1) + 1) + ' ' + (48 - (42 * (x - low)) / range),
    )
    .join(' ')
  return (
    <svg className="spark" viewBox="0 0 120 54" preserveAspectRatio="none" aria-hidden>
      <defs>
        <linearGradient id={id} x2="0" y2="1">
          <stop stopColor={color} stopOpacity=".19" />
          <stop offset="1" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={path + 'L119 54H1Z'} fill={'url(#' + id + ')'} />
      <path
        d={path}
        stroke={color}
        strokeWidth="2"
        vectorEffect="non-scaling-stroke"
        strokeLinejoin="round"
        fill="none"
      />
    </svg>
  )
}
export function Curve({ rows, field, title }: { rows: Data[]; field: string; title: string }) {
  const [idx, set] = useState<number>()
  if (rows.length < 2 || rows.some((r) => !Number.isFinite(r[field]))) return null
  const row = rows[idx ?? rows.length - 1] || rows.at(-1)
  return (
    <figure className="curve">
      <figcaption className="between">
        <b>{title}</b>
        <span>
          {row.date}　{fmt(row[field], 4)}
        </span>
      </figcaption>
      <div
        onPointerMove={(e) => {
          const rect = e.currentTarget.getBoundingClientRect()
          set(Math.round(((e.clientX - rect.left) / rect.width) * (rows.length - 1)))
        }}
        onPointerLeave={() => set(undefined)}
      >
        <Spark values={rows.map((r) => r[field])} />
      </div>
      <small className="between">
        {rows[0].date}
        <span>{rows.at(-1)?.date}</span>
      </small>
    </figure>
  )
}
function MathText({ tex, block = false }: { tex: string; block?: boolean }) {
  const source = tex.replace(
    /\\?\$([A-Za-z_]\w*)/g,
    (_, name: string) => '\\mathrm{' + name.replaceAll('_', '\\_') + '}',
  )
  try {
    const html = katex.renderToString(source, {
      output: 'mathml',
      trust: false,
      strict: 'ignore',
      displayMode: block,
    })
    return <span className={block ? 'equation' : 'math'} dangerouslySetInnerHTML={{ __html: html }} />
  } catch {
    return <code>{tex}</code>
  }
}
export function Formula({ source }: { source: string }) {
  const parts = formulaParts(source)
  const names: Record<string, string> = {
    window: '窗口',
    min_periods: '最少样本',
    window_long: '长窗口',
    window_short: '短窗口',
  }
  return (
    <div className="formula">
      {parts.map((p, i) =>
        p.type === 'math' ? (
          <MathText key={i} tex={p.value} block />
        ) : p.type === 'note' ? (
          <p key={i}>
            <Inline text={p.value} />
          </p>
        ) : null,
      )}
      <div className="flex">
        {parts.map((p, i) =>
          p.key ? (
            <span key={i}>
              {names[p.key] || p.key} <b>{p.value}</b>
            </span>
          ) : null,
        )}
      </div>
    </div>
  )
}
type Citation = { ids?: string[]; open?: (i: number) => void }
export function Inline({ text = '', ids = [], open }: { text: string } & Citation) {
  // Some hypotheses provide bare mathematical notation outside the structured task.
  text = text.replace(/((?:^|\n)\s*(?:计算)?公式[：:]\s*)([^。\n，；]+)/g, (line, label, raw) => {
    if (!/[_{}×÷]/.test(raw) || /[\u4e00-\u9fff$\\]/.test(raw)) return line
    const tex = raw
      .replaceAll('×', '\\times ')
      .replaceAll('÷', '\\div ')
      .replaceAll('−', '-')
      .replaceAll('…', '\\ldots ')
      .replace(/\b(ln|log|exp)\s*\(/g, '\\$1(')
      .replace(/\b(mean|std|max|min)\s*\(/g, '\\operatorname{$1}(')
    return label + '\\[' + tex + '\\]'
  })
  const result: ReactNode[] = []
  let offset = 0
  for (const m of text.matchAll(
    /\[?E-[a-zA-Z0-9]+(?::[\w]+)?\]?|\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\\\(.+?\\\)|\$(?![\s$])(?:\\.|[^$\\\n])+?(?<!\s)\$(?![\w$])|\$[a-zA-Z_]\w*/g,
  )) {
    const val = m[0],
      index = ids.indexOf(val.replace(/[\[\]]/g, '').split(':')[0])
    result.push(text.slice(offset, m.index))
    if (index >= 0 && open)
      result.push(
        <button
          key={m.index}
          className="citation"
          title={val}
          aria-label={'查看证据 ' + val}
          onClick={() => open(index)}
        >
          {index + 1}
        </button>,
      )
    else if (/^\[?E-/.test(val)) result.push(val)
    else {
      const n = /^\$\$|^\\/.test(val) ? 2 : val.endsWith('$') ? 1 : 0
      result.push(
        <MathText key={m.index} tex={n ? val.slice(n, -n) : val} block={n === 2 && !val.startsWith('\\(')} />,
      )
    }
    offset = m.index! + val.length
  }
  return (
    <>
      {result}
      {text.slice(offset)}
    </>
  )
}
export function Reading({
  text,
  reading,
  read,
  ...links
}: { text: string; reading?: number; read?: (i: number) => void } & Citation) {
  const [local, change] = useState(0)
  const tab = reading ?? local,
    set = read ?? change
  const groups = analysisGroups(text)
  const lead = groups.find((g) => ['结论', '规则', '主要判断'].includes(g.label)) || groups[0]
  if (!lead) return null
  const reason = groups.find((g) => g.label === '理由' && g !== lead)
  const rest = groups.filter((g) => g !== lead && g !== reason)
  if (!lead.label && lead.value.includes('。')) {
    const cut = lead.value.indexOf('。') + 1
    if (cut < lead.value.length) rest.unshift({ label: '分析说明', value: lead.value.slice(cut) })
    lead.value = lead.value.slice(0, cut)
  }
  function body(g: typeof lead) {
    const { items, intro, tail } = analysisItems(g.value)
    return (
      <>
        {g.label && <h4>{g.label}</h4>}
        {intro && (
          <p>
            <Inline text={intro} {...links} />
          </p>
        )}
        {!!items.length && (
          <ol>
            {items.map((s, i) => (
              <li key={i}>
                <Inline text={s} {...links} />
              </li>
            ))}
          </ol>
        )}
        {tail
          .split(/\n+|(?<=。)(?=\S)/)
          .filter(Boolean)
          .map((v, i) => (
            <p key={i}>
              <Inline text={v} {...links} />
            </p>
          ))}
      </>
    )
  }
  return (
    <div className="reading">
      <div className="lead">{body(lead)}</div>
      {reason && body(reason)}
      {rest.length > 1 && (
        <nav className="tabs">
          {rest.map((g, i) => (
            <button key={i} onClick={() => set(i)} aria-pressed={i === tab}>
              {g.label.startsWith('信号全部') ? '信号' : g.label || '范围'}
            </button>
          ))}
        </nav>
      )}
      {!!rest.length && body(rest[tab] || rest[0])}
    </div>
  )
}
export function ReportText({ text }: { text: string }) {
  const toc = Array.from(text.matchAll(/^#{1,4}\s+(.+)$/gm))
  const prefix = useId()
  const heading = (line = 0) => prefix + '-' + line
  return (
    <article className="report">
      {toc.length > 1 && (
        <details>
          <summary>报告目录 · {toc.length} 节</summary>
          <nav className="toc">
            {toc.map((m) => {
              const id = heading(text.slice(0, m.index).split('\n').length)
              return (
                <a href={'#' + id} key={id}>
                  {m[1].replaceAll('**', '')}
                </a>
              )
            })}
          </nav>
        </details>
      )}
      <Markdown
        remarkPlugins={[gfm]}
        components={{
          h1: ({ node, children }) => <h2 id={heading(node?.position?.start.line)}>{children}</h2>,
          h2: ({ node, children }) => <h2 id={heading(node?.position?.start.line)}>{children}</h2>,
          h3: ({ node, children }) => <h3 id={heading(node?.position?.start.line)}>{children}</h3>,
          h4: ({ node, children }) => <h4 id={heading(node?.position?.start.line)}>{children}</h4>,
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noopener noreferrer">
              {children}
            </a>
          ),
          img: ({ alt }) => <span>{alt}</span>,
          p: ({ children }) => <p>{typeof children === 'string' ? <Inline text={children} /> : children}</p>,
          table: ({ children }) => (
            <div className="scroll">
              <table>{children}</table>
            </div>
          ),
        }}
      >
        {text}
      </Markdown>
    </article>
  )
}
export function Pager({ page, count, change }: { page: number; count: number; change: (n: number) => void }) {
  return count > 1 ? (
    <div className="flex pager">
      <button disabled={!page} aria-label="上一页" onClick={() => change(page - 1)}>
        <ChevronLeft />
      </button>
      {page + 1} / {count}
      <button disabled={page + 1 >= count} aria-label="下一页" onClick={() => change(page + 1)}>
        <ChevronRight />
      </button>
    </div>
  ) : null
}
function DocumentView({ id, close }: { id: string; close: () => void }) {
  const [page, set] = useState(0)
  const url = '/api/documents/' + esc(id) + '?page=' + (page + 1)
  const { data, error, refresh } = useResource(url, () => api(url))
  return (
    <Modal title={data?.title || '原文'} close={close}>
      <ErrorBox error={error} retry={refresh} />
      {data && (
        <>
          <pre>{data.text || '本页无文字层'}</pre>
          <Pager page={page} count={data.pages} change={set} />
        </>
      )}
    </Modal>
  )
}
const headings: Record<string, string> = {
  date: '日期',
  open: '开盘',
  close: '收盘',
  high: '最高',
  low: '最低',
  volume: '成交量',
  amount: '成交额',
  source: '来源',
  provider: '渠道',
  premium_pct: '折溢价率 (%)',
  unit_nav: '单位净值',
  title: '标题',
  published: '发布时间',
  document_id: '原文',
  symbol: '代码',
  weight_pct: '权重 (%)',
  gap_pct: '开盘缺口 (%)',
  before_pct: '开盘至 09:35 (%)',
  after_pct: '09:35 至收盘 (%)',
  entry: '成交参考价',
  name: '名称',
  adjustment: '复权口径',
}
export function Table({ rows }: { rows: Data[] }) {
  const [page, set] = useState(0),
    [doc, show] = useState('')
  const keys = [...new Set(rows.flatMap(Object.keys))]
  const index = Math.min(page, Math.ceil(rows.length / 50) - 1)
  if (!rows.length) return <p className="muted">没有匹配的记录</p>
  function cell(k: string, v: unknown) {
    if (v == null) return '—'
    if (k === 'document_id' && v) return <button onClick={() => show(String(v))}>阅读原文</button>
    if (typeof v === 'string' && /^https?:\/\//i.test(v))
      return (
        <a href={v} target="_blank" rel="noopener noreferrer">
          来源 <ExternalLink />
        </a>
      )
    return typeof v === 'object' ? JSON.stringify(v) : String(v)
  }
  return (
    <>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              {keys.map((k) => (
                <th key={k}>{headings[k] || k}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.slice(index * 50, index * 50 + 50).map((row, i) => (
              <tr key={i}>
                {keys.map((k) => (
                  <td key={k}>{cell(k, row[k])}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pager page={index} count={Math.ceil(rows.length / 50)} change={set} />
      {doc && <DocumentView id={doc} close={() => show('')} />}
    </>
  )
}
