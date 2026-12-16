import { useState } from 'react'
import { ArrowLeft, Search } from 'lucide-react'
import { roleNames, roleGroups, toolNames, time, type Data, labels } from './core'
import { Reading, Inline, Status, Raw, Table, Curve } from './ui'

export function Packet({ packet, repeat }: { packet: Data; repeat?: (p: Data) => void }) {
  const result = packet.result ?? packet
  const data = result.result ?? result
  const coverage = packet.receipt_coverage || {}
  const groups: Record<string, Data[]> = {}
  function add(key: string, rows: unknown) {
    if (
      Array.isArray(rows) &&
      rows.length &&
      rows.every((r) => r && typeof r === 'object' && !Array.isArray(r))
    )
      groups[key] = rows
  }
  if (Array.isArray(data)) add('记录', data)
  else {
    for (const [k, v] of Object.entries(data)) add(k, v)
    for (const [k, v] of Object.entries(data.data || {})) add(k, v)
    if (Array.isArray(data.indexes)) for (const x of data.indexes) add(x.symbol, x.daily)
    if (data.rows && !Array.isArray(data.rows))
      add(
        'rows',
        Object.entries<Data>(data.rows).map(([date, r]) => ({ date, ...r })),
      )
  }
  const [search, setSearch] = useState('')
  const [high, setHigh] = useState(false)
  const [dataset, setDataset] = useState('')
  const names = Object.keys(groups)
  const current = groups[dataset] ? dataset : groups.rows ? 'rows' : names[0]
  const rows = groups[current] || []
  const hasGap = rows.some((r) => r.gap_pct != null)
  const found = rows.filter(
    (r) =>
      (!high || !hasGap || r.gap_pct > 0) &&
      (!search || JSON.stringify(r).toLowerCase().includes(search.toLowerCase())),
  )
  const field = ['close', 'unit_nav', 'premium_pct'].find((k) =>
    found.every((r) => r.date && Number.isFinite(r[k])),
  )
  return (
    <div className="packet">
      <div className="flex">
        {result.status && <Status value={result.status} />}
        <small>
          {[result.symbol, result.window?.join?.(' — '), result.source || result.access]
            .filter((v) => typeof v === 'string')
            .join(' · ')}
        </small>
        {repeat && result.window && <button onClick={() => repeat(result)}>用此范围继续研究</button>}
      </div>
      {[
        ...new Set(
          [
            ...(Array.isArray(result.warnings) ? result.warnings : []),
            result.gap,
            coverage.gap,
            result.detail,
            result.error,
          ].filter((v) => typeof v === 'string'),
        ),
      ].map((v, i) => (
        <p className="warning" key={i}>
          {v}
        </p>
      ))}
      {result.note && <p>{result.note}</p>}
      {packet.followup?.reason && <p>{packet.followup.reason}</p>}
      {data.summary && <Raw title="统计摘要" value={data.summary} />}
      {!!rows.length && (
        <>
          <div className="between">
            <div className="flex">
              {names.length > 1 && (
                <select value={current} onChange={(e) => setDataset(e.target.value)}>
                  {names.map((n) => (
                    <option key={n}>{n}</option>
                  ))}
                </select>
              )}
              {hasGap && (
                <label className="check">
                  <input type="checkbox" checked={high} onChange={(e) => setHigh(e.target.checked)} />
                  只看高开日
                </label>
              )}
              <small>
                {found.length} / {rows.length} 条
              </small>
            </div>
            <label className="search">
              <Search />
              <input
                value={search}
                placeholder="查找日期或字段值"
                onChange={(e) => setSearch(e.target.value)}
              />
            </label>
          </div>
          {field && (
            <Curve
              rows={found}
              field={field}
              title={field === 'premium_pct' ? '折溢价率 (%)' : field === 'unit_nav' ? '单位净值' : '收盘价'}
            />
          )}
          <Table key={current + search + high} rows={found} />
        </>
      )}
      {!rows.length && typeof data.text === 'string' && <pre>{data.text}</pre>}
      {packet.request && <Raw title="查询参数" value={packet.request} />}
      <Raw value={packet} title="完整回执与来源" />
    </div>
  )
}
export const queryName = (q: Data) => {
  const a = q.request?.arguments || {}
  const tool = q.request?.tool
  return [
    q.result?.dataset_title || toolNames[tool] || tool,
    a.dataset,
    a.symbol,
    a.day || a.event_day,
    a.evidence_id,
  ]
    .filter(Boolean)
    .join(' · ')
}
type Link = { index: number; role: string }
export function Evidence({ round, link, back }: { round: Data; link?: Link; back: () => void }) {
  const [source, setSource] = useState(round.rd_queries?.length ? 'rd' : 'trading')
  const [term, setTerm] = useState('')
  const plan = round.rd_search || {}
  const attempts = new Map<string, Data>()
  for (const event of plan.events || []) {
    const key = event.batch + '-' + event.attempt
    const start = attempts.get(key)?.start || event.at
    attempts.set(key, { ...event, start })
  }
  const queries: Data[] = round[source + '_queries'] || []
  const errors = queries.filter((q) =>
    ['invalid_parameters', 'failed', 'permission_denied', 'unavailable'].includes(q.result?.status),
  )
  const types = new Map<string, number>()
  for (const q of queries) {
    const key = q.result?.dataset_title || toolNames[q.request?.tool] || q.request?.tool
    types.set(key, (types.get(key) || 0) + 1)
  }
  const selected = link && round.trading_queries?.[link.index]
  if (selected && link)
    return (
      <>
        <button onClick={back}>
          <ArrowLeft />
          返回{roleNames[link.role] || link.role}
        </button>
        <h3>
          证据 {link.index + 1} · {queryName(selected)}
        </h3>
        <Packet packet={selected} />
      </>
    )
  return (
    <>
      <div className="between">
        <nav className="tabs">
          {['rd', 'trading'].map((k) => (
            <button
              key={k}
              aria-pressed={source === k}
              onClick={() => {
                setSource(k)
                setTerm('')
              }}
            >
              {k === 'rd' ? 'RD 补查' : 'Trading 查数'} · {round[k + '_queries']?.length || 0}
            </button>
          ))}
        </nav>
        <label className="search">
          <Search />
          <input value={term} onChange={(e) => setTerm(e.target.value)} placeholder="工具、角色或证据编号" />
        </label>
      </div>
      {source === 'rd' && (
        <>
          {plan.stop && (
            <p className="note">
              {plan.stop}　{plan.remaining?.reason}
            </p>
          )}
          {plan.reason && <p>{plan.reason}</p>}
          {plan.report && <Reading text={plan.report} />}
          {plan.actions?.length > 0 && (
            <Raw
              title="深度调查计划与分派记录"
              value={{ actions: plan.actions, todos: plan.todos, delegations: round.delegations }}
            />
          )}
          {!!attempts.size && (
            <details>
              <summary>
                规划请求 {attempts.size} 次 ·{' '}
                {[...attempts.values()].filter((e) => e.status === '已回复').length} 次已回复
              </summary>
              <Table
                rows={[...attempts.values()].map((e) => ({
                  批次: e.batch,
                  尝试: e.attempt,
                  开始: time(e.start),
                  状态: e.status,
                  '耗时（秒）':
                    e.at === e.start ? '—' : Math.round((Date.parse(e.at) - Date.parse(e.start)) / 1000),
                  输入字符: e.prompt_chars,
                  说明: e.reason,
                }))}
              />
            </details>
          )}
        </>
      )}
      <p className="muted">{[...types].map(([k, n]) => k + ' × ' + n).join('　')}</p>
      {!!errors.length && (
        <div className="warning">
          {errors.length} 次调用未成功
          <ul>
            {errors.map((q, i) => (
              <li key={i}>
                {queryName(q)} · {q.result.detail || q.result.gap || labels[q.result.status]}
              </li>
            ))}
          </ul>
        </div>
      )}
      {!queries.length && <p>该阶段还没有工具记录。</p>}
      {queries.map((q, i) => {
        const title = [q.batch ? '第 ' + q.batch + ' 批' : '', roleNames[q.role], queryName(q), q.evidence_id]
          .filter(Boolean)
          .join(' · ')
        return title.toLowerCase().includes(term.toLowerCase()) ? (
          <Receipt key={source + i} title={i + 1 + '　' + title} packet={q} />
        ) : null
      })}
    </>
  )
}
export function Receipt({
  packet,
  title,
  repeat,
}: {
  packet: Data
  title: string
  repeat?: (p: Data) => void
}) {
  const [opened, set] = useState(false)
  return (
    <details onToggle={(e) => set(e.currentTarget.open)}>
      <summary>
        {title}　
        {(packet.result?.status || packet.status) && <Status value={packet.result?.status || packet.status} />}
      </summary>
      {opened && <Packet packet={packet} repeat={repeat} />}
    </details>
  )
}

export function rolesFor(round: Data): string[] {
  const t = round.trading_team || {}
  return [
    ...new Set<string>([
      ...(t.expected_roles || []),
      ...Object.keys(t.reports || {}),
      ...Object.keys(t.role_deliveries || {}),
    ]),
  ]
}
export function roleState(t: Data, role: string, status: string) {
  const delivery = t.role_deliveries?.[role],
    report = t.reports?.[role]
  const active = t.active_roles?.includes(role) || t.active_role === role
  if (active && status === 'running') return report ? '复核中' : '进行中'
  if (active && status === 'paused') return '已暂停'
  if (delivery?.status === 'in_progress' && status !== 'running') return '已中断'
  const states: Record<string, string> = {
    complete: '已交稿',
    partial: '部分完成',
    facts_only: '仅有事实',
    abstained: '主动弃权',
    unavailable: '未交稿',
    in_progress: '进行中',
  }
  if (t.research_audit?.fact_reviews?.[role]?.some((r: Data) => r.unresolved?.length)) return '复核未通过'
  return (
    states[delivery?.status] ||
    (report
      ? report.startsWith('模型未交')
        ? '未交稿'
        : '已交稿'
      : ['running', 'queued', 'paused'].includes(status)
        ? '等待交稿'
        : '未运行')
  )
}
const sections: Record<string, string> = {
  hypothesis: '待检验假设',
  opinion: '角色判断',
  observation: '研究观察',
  fact: '回执事实',
}
export function Team({
  round,
  status,
  role,
  select,
  open,
  section,
  choose,
  reading,
  read,
}: {
  round: Data
  status: string
  role: string
  select: (r: string) => void
  open: (link: Link) => void
  section: number
  choose: (n: number) => void
  reading: number
  read: (n: number) => void
}) {
  const team = round.trading_team || {},
    roles = rolesFor(round)
  const queries: Data[] = round.trading_queries || []
  const current = roles.includes(role)
    ? role
    : team.active_role || (team.reports?.research_manager_v2 ? 'research_manager_v2' : roles[0])
  if (!current) return <p>等待分析师分工。</p>
  const d = team.role_deliveries?.[current] || {},
    entries: Data[] = d.sections || []
  const index = section
  const s = entries[index] || entries[0]
  const report = team.reports?.[current] || ''
  const ids = queries.map((q) => q.evidence_id)
  const cited = new Set(entries.flatMap((x) => x.evidence_ids || []).map((id) => id.split(':')[0]))
  const related = queries
    .map((q, i) => ({ q, i }))
    .filter(({ q }) => q.role === current || cited.has(q.evidence_id))
  const jump = (i: number) => open({ index: i, role: current })
  const assessment = d.assessment?.state
  const groupSet = new Set(Object.values(roleGroups).flatMap(Object.keys))
  const groups = [
    ...Object.entries(roleGroups).map(([title, obj]) => ({
      title,
      items: Object.keys(obj).filter((k) => roles.includes(k)),
    })),
    { title: '其他', items: roles.filter((r) => !groupSet.has(r)) },
  ]
  return (
    <div className="team">
      <nav aria-label="研究角色">
        {groups
          .filter((g) => g.items.length)
          .map((g) => (
            <div key={g.title}>
              <small>{g.title}</small>
              {g.items.map((r) => (
                <button key={r} aria-pressed={r === current} onClick={() => select(r)}>
                  <b>{roleNames[r] || r}</b>
                  <small>{roleState(team, r, status)}</small>
                </button>
              ))}
            </div>
          ))}
      </nav>
      <article key={current}>
        <header className="between">
          <h3>{roleNames[current] || current}</h3>
          <span>{roleState(team, current, status)}</span>
        </header>
        <small>
          {d.facts?.length || 0} 条登记事实　{related.length} 份相关回执　{d.pending?.length || 0} 个待查问题
        </small>
        {assessment && assessment !== 'linked' && (
          <p className="warning">
            {(
              {
                coverage_only: '仅有覆盖信息',
                page_only: '仅有分页证据',
                unlinked: '未关联原始回执',
                facts_only: '仅有工具事实',
                abstained: '研究经理主动弃权',
                unavailable: '未交付有效结论',
              } as Record<string, string>
            )[assessment] || assessment}
          </p>
        )}
        {d.assessment?.repeated_with?.length > 0 && (
          <p>与 {d.assessment.repeated_with.map((r: string) => roleNames[r] || r).join('、')} 存在重复观点</p>
        )}
        {entries.length > 1 && (
          <div className="tabs">
            {entries.map((e, i) => (
              <button key={i} aria-pressed={i === index} onClick={() => choose(i)}>
                {i + 1} · {sections[e.kind] || '意见'}
              </button>
            ))}
          </div>
        )}
        {s?.question && index > 0 && <h4>{s.question}</h4>}
        <Reading
          key={index}
          text={s?.text || report || '暂无交付正文'}
          ids={ids}
          open={jump}
          reading={reading}
          read={read}
        />
        {d.pending?.length > 0 && (
          <div className="warning">
            <h4>待查问题</h4>
            {d.pending.map((v: string, i: number) => (
              <p key={i}>
                <Inline text={v} ids={ids} open={jump} />
              </p>
            ))}
          </div>
        )}
        {d.handoffs?.length > 0 && (
          <section>
            <h4>下游验证</h4>
            {d.handoffs.map((h: Data, i: number) => (
              <p key={i}>
                {h.target}　{h.text}
              </p>
            ))}
          </section>
        )}
        {d.facts?.length > 0 && (
          <details>
            <summary>回执事实 · {d.facts.length}</summary>
            {d.facts.map((f: Data, i: number) => (
              <p key={i}>
                <Inline text={'[' + f.id + '] ' + f.text} ids={ids} open={jump} />
              </p>
            ))}
          </details>
        )}
        {!!related.length && (
          <details>
            <summary>本角色查询与引用 · {related.length}</summary>
            {related.map(({ q, i }) => (
              <button key={i} onClick={() => jump(i)}>
                {i + 1} · {queryName(q)}
              </button>
            ))}
          </details>
        )}
        {report && <Raw value={report} title="归档交付原文" />}
        {team.earlier_reports?.[current] && <Raw value={team.earlier_reports[current]} title="复核前原文" />}
        {team.research_audit?.fact_reviews?.[current] && (
          <Raw value={team.research_audit.fact_reviews[current]} title="核验记录" />
        )}
        {team.role_timing?.[current] && <Raw title="执行时间" value={team.role_timing[current]} />}
      </article>
    </div>
  )
}
