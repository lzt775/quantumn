import type { Data } from './core'

const base = (id: string) => id.split(':')[0]
const hasId = (ids: string[] = [], id: string) => ids.some((x) => base(x) === id)
const triggers: Record<string, string> = {
  preflight: '预先核对',
  specialist: '专业工具',
  model: '自主查询',
  followup: '沿线索追查',
}
function coverage(q: Data) {
  const c = q.receipt_coverage || {},
    r = q.result || {},
    d = r.result ?? r
  const status = [r.status, d.status]
  const reason = [r.error, d.error, c.gap, r.gap, d.gap, r.detail, d.detail].find(
    (v) => typeof v === 'string' && v,
  )
  const n = [
    d.row_page?.length,
    d.rows?.length,
    c.aligned,
    c.matched,
    c.rows_count,
    c.events_count,
    c.holdings_count,
    d.matched,
    d.rows_count,
    d.aligned,
    d.items?.length,
    d.reports?.length,
  ].find(Number.isFinite)
  const count = n == null ? '' : n + ' 条'
  if (
    r.error ||
    d.error ||
    status.some((x) =>
      ['invalid_parameters', 'failed', 'permission_denied', 'error', 'unavailable'].includes(x),
    )
  )
    return { label: '调用失败', issue: true, reason, count }
  if (status.some((x) => ['outside_coverage', 'no_match', 'empty'].includes(x)) || n === 0 || r.result === null)
    return { label: '无匹配数据', issue: true, reason, count }
  if (c.gap || d.gap || r.gap || status.includes('partial') || c.returned_sessions < c.available_sessions)
    return { label: '覆盖缺口', issue: true, reason, count }
  return {
    label: n > 0 ? '有数据' : q.result && Object.keys(r).length ? '已返回' : '未记录结果',
    issue: !q.result || !Object.keys(r).length,
    reason,
    count,
  }
}
function signature(obj: any): string {
  if (!obj || typeof obj !== 'object') return JSON.stringify(obj)
  if (Array.isArray(obj)) return JSON.stringify(obj.map(signature))
  return JSON.stringify(
    Object.keys(obj)
      .sort()
      .map((k) => [k, signature(obj[k])]),
  )
}
export function trace(round: Data) {
  const team = round.trading_team || {},
    plan = round.rd_search || {}
  const rows = ['trading', 'rd'].flatMap((source) =>
    ((round[source + '_queries'] || []) as Data[]).map((q, i) => {
      const id: string = q.evidence_id || (source === 'rd' ? 'RD-' + (i + 1) : '')
      const meta = team.research_audit?.tools?.[id] || {}
      const uses: Data[] = meta.uses || team.receipt_uses?.[id] || []
      const users = [
        ...new Set<string>([q.role, ...(meta.roles || []), ...uses.map((u) => u.role)].filter(Boolean)),
      ]
      const cited = Object.entries<Data>(team.role_deliveries || {})
        .filter(([, d]) => d.sections?.some((s: Data) => hasId(s.evidence_ids, id)))
        .map(([role]) => role)
      const relied = hasId(plan.relied_on, id)
      const via = (role: string) =>
        [...new Set(uses.filter((u) => u.role === role).map((u) => triggers[u.trigger] || u.trigger))].join(
          '、',
        )
      return {
        q,
        i,
        id,
        source,
        key: source + i,
        users,
        cited,
        relied,
        via,
        health: coverage(q),
        parent: '',
        purpose: q.purpose || q.followup?.reason || '',
      }
    }),
  )
  const requests = new Map<string, string>()
  for (const row of rows) {
    const q = row.q,
      arg = q.request?.arguments || q.request
    const parent = q.followup?.parent
    row.parent =
      (q.request?.tool === 'read_evidence' && arg.evidence_id
        ? base(arg.evidence_id)
        : parent
          ? requests.get(signature(parent))
          : '') || ''
    if (q.request && row.id) requests.set(signature(q.request), row.id)
  }
  return rows
}
export type TraceRow = ReturnType<typeof trace>[number]
export function planning(events: Data[] = []) {
  const rows: Data[] = []
  for (const e of events) {
    const last = rows.at(-1)
    if (
      last &&
      last.batch === e.batch &&
      last.attempt === e.attempt &&
      last.status === '等待回复' &&
      e.status !== '等待回复'
    )
      Object.assign(last, e)
    else rows.push({ ...e, start: e.at })
  }
  return rows
}
