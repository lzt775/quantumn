import { trace, planning, type TraceRow } from './investigation'
import { useState } from 'react'
import { ArrowLeft, Search } from 'lucide-react'
import { roleNames, roleGroups, toolNames, time, type Data } from './core'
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
  const a = q.request?.arguments || q.request || {}
  const tool = q.request?.tool
  return [
    q.result?.dataset_title || toolNames[tool] || tool,
    a.dataset,
    a.symbol || a.fund,
    a.day || a.event_day || [a.start, a.end].filter(Boolean).join(' 至 '),
    Number.isInteger(a.row_offset) && '从第 ' + (a.row_offset + 1) + ' 行',
    Number.isInteger(a.page) && '页码 ' + a.page,
    a.evidence_id,
  ]
    .filter(Boolean)
    .join(' · ')
}
type Link = { index: number; role: string }
function TraceSummary({ row }: { row: TraceRow }) {
  const { health, q, users, cited, relied } = row
  return (
    <div className="trace-summary">
      <span className={health.issue ? 'trace-issue' : 'trace-ok'}>
        {health.label} {health.count}
      </span>
      {q.batch && <span>第 {q.batch} 批</span>}
      {q.role && <span>首查 · {roleNames[q.role] || q.role}</span>}
      {users.length > 1 && <span>共享给 {users.length - 1} 个角色</span>}
      {row.parent && <span>追查 {row.parent}</span>}
      {!!cited.length && <span>{cited.length} 个角色引用</span>}
      {relied && <span>RD 已引用</span>}
      {Number.isFinite(q.duration_ms) && (
        <span>{q.duration_ms < 1000 ? q.duration_ms + ' ms' : (q.duration_ms / 1000).toFixed(1) + ' 秒'}</span>
      )}
    </div>
  )
}
function TraceDetail({ row, all, go }: { row: TraceRow; all: TraceRow[]; go: (key: string) => void }) {
  const { q, users, cited, via, purpose } = row
  const parents = all.filter((x) => x.id && x.id === row.parent)
  const children = all.filter((x) => row.id && x.parent === row.id)
  return (
    <article className="trace-detail" key={row.key}>
      <small>
        {row.source === 'rd' ? 'RD 补查' : 'Trading 查数'}　{row.id}
      </small>
      <h3>{queryName(q)}</h3>
      <TraceSummary row={row} />
      <p>{purpose || '未单独记录查询目的'}</p>
      <div className="trace-relations">
        {users.map((r) => (
          <span key={r}>
            {r === q.role ? '首查' : '共享读取'} · {roleNames[r] || r} {via(r)}
          </span>
        ))}
        {cited.map((r) => (
          <span key={'cite' + r}>正文引用 · {roleNames[r] || r}</span>
        ))}
        {parents.map((p) => (
          <button key={p.key} onClick={() => go(p.key)}>
            上游回执 · {p.id}
          </button>
        ))}
      </div>
      {children.length > 0 && (
        <div className="trace-children" aria-label="后续核查">
          {children.map((p) => (
            <button key={p.key} onClick={() => go(p.key)}>
              <b>后续核查 · {p.id}</b>
              <span>{queryName(p.q)}</span>
              <small className={p.health.issue ? 'trace-issue' : 'trace-ok'}>
                {p.health.label} {p.health.count}
              </small>
            </button>
          ))}
        </div>
      )}
      <Packet packet={q} />
    </article>
  )
}
export function Evidence({
  round,
  link,
  back,
  status,
}: {
  round: Data
  link?: Link
  back: () => void
  status: string
}) {
  const [source, setSource] = useState(
    round.rd_queries?.length || round.rd_search?.planning_batches || round.rd_search?.actions
      ? 'rd'
      : 'trading',
  )
  const [term, setTerm] = useState('')
  const [filter, filterBy] = useState('全部')
  const [path, navigate] = useState<string[]>([])
  const plan = round.rd_search || {}
  const attempts = planning(plan.events)
  const all = trace(round)
  const queries = all.filter((r) => r.source === source)
  const selected = all.find((r) => r.key === (path.at(-1) ?? (link ? 'trading' + link.index : '')))
  const groups: Record<string, TraceRow[]> = {
    全部: queries,
    失败与缺口: queries.filter((r) => r.health.issue),
    已引用: queries.filter((r) => r.relied || r.cited.length),
    下钻: queries.filter((r) => r.parent || r.q.followup || r.q.request?.tool === 'read_evidence'),
  }
  const found = groups[filter].filter((r) =>
    [
      queryName(r.q),
      r.id,
      r.purpose,
      r.parent,
      r.health.reason,
      ...[...r.users, ...r.cited].map((k) => roleNames[k] || k),
    ]
      .join(' ')
      .toLowerCase()
      .includes(term.trim().toLowerCase()),
  )
  if (selected)
    return (
      <>
        <button onClick={() => (path.length ? navigate(path.slice(0, -1)) : back())}>
          <ArrowLeft />
          返回
          {path.length > 1 || (path.length && link)
            ? '上一级回执'
            : link
              ? roleNames[link.role] || link.role
              : '查数列表'}
        </button>
        <TraceDetail row={selected} all={all} go={(key) => navigate([...path, key])} />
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
                filterBy('全部')
                setTerm('')
              }}
            >
              {k === 'rd' ? 'RD 补查' : 'Trading 查数'} · {round[k + '_queries']?.length || 0}
            </button>
          ))}
        </nav>
        <label className="search">
          <Search />
          <input
            value={term}
            onChange={(e) => setTerm(e.target.value)}
            placeholder="查目的、角色、工具或编号"
          />
        </label>
      </div>
      {source === 'rd' && (
        <>
          {plan.active_batch && (
            <div className="note">
              <b>
                第 {plan.active_batch.batch} 批 · {status === 'running' ? '等待工具回执' : '未收到整批回执'}
              </b>
              {plan.active_batch.requests.map((r: Data, i: number) => (
                <p key={i}>
                  {queryName(r)}　{r.purpose}
                </p>
              ))}
            </div>
          )}
          {plan.relied_on?.length > 0 && (
            <div className="trace-relations">
              RD 明确引用{' '}
              {plan.relied_on.map((id: string) => {
                const match = all.find((r) => r.id === id.split(':')[0])
                return match ? (
                  <button key={id} onClick={() => navigate([match.key])}>
                    {id}
                  </button>
                ) : (
                  <span key={id}>{id}</span>
                )
              })}
            </div>
          )}
          {plan.stop && (
            <p className="note">
              {plan.stop}　{plan.remaining?.reason}
            </p>
          )}
          {plan.reason && <p>{plan.reason}</p>}
          {plan.report && <Reading text={plan.report} />}
          {plan.todos?.length > 0 && (
            <Table
              rows={plan.todos.map((todo: Data) => ({
                调查任务: todo.content,
                状态:
                  ({ pending: '待查', in_progress: '调查中', completed: '已完成' } as Record<string, string>)[
                    todo.status
                  ] || todo.status,
              }))}
            />
          )}
          {plan.actions?.length > 0 && (
            <>
              <Table
                rows={plan.actions.map((a: Data) => ({
                  操作:
                    ({ query: '查询', reuse: '复用', delegate: '委派' } as Record<string, string>)[a.action] ||
                    a.action,
                  工具: toolNames[a.tool] || a.tool,
                  目的: a.purpose || '未记录',
                  回执: a.evidence_id,
                }))}
              />
              <Raw
                title="深度调查计划与分派记录"
                value={{ actions: plan.actions, todos: plan.todos, delegations: round.delegations }}
              />
            </>
          )}
          {!!attempts.length && (
            <details>
              <summary>
                规划请求 {attempts.length} 次 · {attempts.filter((e) => e.status === '已回复').length} 次已回复
              </summary>
              <Table
                rows={attempts.map((e) => ({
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

      <nav className="trace-filter" aria-label="筛选回执">
        {Object.entries(groups).map(([name, list]) => (
          <button key={name} aria-pressed={filter === name} onClick={() => filterBy(name)}>
            {name} · {list.length}
          </button>
        ))}
      </nav>
      {!found.length && <p>{queries.length ? '没有符合筛选的回执。' : '该阶段还没有工具记录。'}</p>}
      <div className="trace-list">
        {found.map((row) => (
          <button key={row.key} onClick={() => navigate([row.key])}>
            <b>{queryName(row.q)}</b>
            <small>{row.id}</small>
            {row.purpose && <p>{row.purpose}</p>}
            {row.health.reason && <p>{row.health.reason}</p>}
            <TraceSummary row={row} />
          </button>
        ))}
      </div>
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
  if (t.research_audit?.fact_reviews?.[role]?.some((r: Data) => r.unresolved?.length))
    return delivery?.status === 'partial' && delivery.sections?.length ? '部分通过' : '复核未通过'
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
  const reviews: Data[] = team.research_audit?.fact_reviews?.[current] || []
  const refs = new Set<string>((s?.evidence_ids || []).map((id: string) => id.split(':')[0]))
  const related = trace(round).filter(
    (r) => r.source === 'trading' && (r.users.includes(current) || r.cited.includes(current)),
  )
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
          {d.facts?.length || 0} 条登记事实　首查 {related.filter((r) => r.q.role === current).length}　共享读取{' '}
          {related.filter((r) => r.q.role !== current && r.users.includes(current)).length}　正文引用{' '}
          {related.filter((r) => r.cited.includes(current)).length}　{d.pending?.length || 0} 个待查问题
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
        <div className="trace-relations">
          {[...refs].map((id) =>
            ids.includes(id) ? (
              <button key={id} onClick={() => jump(ids.indexOf(id))}>
                本节依据 · {queryName(queries[ids.indexOf(id)])} ↗
              </button>
            ) : (
              <span key={id}>{id} · 无对应回执</span>
            ),
          )}
        </div>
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
            <div className="trace-list">
              {related.map(({ q, i, via, users, cited, health }) => (
                <button key={i} onClick={() => jump(i)}>
                  <b>{queryName(q)}</b>
                  <small>{health.label}</small>
                  <p>
                    {q.role === current ? '首查' : users.includes(current) ? '共享读取' : '引用他人回执'}　
                    {via(current)}　{cited.includes(current) && '正文引用'}
                  </p>
                </button>
              ))}
            </div>
          </details>
        )}
        {reviews.map((r, i) => (
          <section key={i} className={r.unresolved?.length ? 'warning' : 'note'}>
            <h4>
              第 {i + 1} 次复核 · {r.unresolved?.length ? '仍有未解决项' : '未记录遗留问题'}
            </h4>
            {r.issues?.map((issue: string, j: number) => (
              <p key={j}>{issue}</p>
            ))}
            {r.unresolved?.map((issue: string, j: number) => (
              <p key={j}>待解决 · {issue}</p>
            ))}
            {r.correction_error && <p>{r.correction_error}</p>}
          </section>
        ))}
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
