// Backend stage IDs are stable. Array positions, labels and response order are not.
const routes = [
  ['trading', 'team', 'Trading 分析'],
  ['rd_research', 'evidence', 'RD 补查'],
  ['direct_exp_gen', 'progress', '提出假设'],
  ['coding', 'coding', '编写与校验'],
  ['running', 'charts', '训练与回测'],
  ['feedback', 'review', '研究评审'],
  ['record', 'memory', '归档'],
] as const

type StageKey = (typeof routes)[number][0]
type Pane = (typeof routes)[number][1] | 'settings'
type Step = { stage: StageKey; state: string; start?: string; duration_ms?: number }
type Timeline = { current?: StageKey; stages: Step[] }
export type Stage = { id: Pane; label: string; state: string; detail: string; start?: string }
export function duration(ms: number) {
  if (!Number.isFinite(ms) || ms < 0) return '已完成'
  const seconds = Math.round(ms / 1000)
  return (seconds >= 60 ? Math.floor(seconds / 60) + ' 分 ' : '') + (seconds % 60) + ' 秒'
}
export function navigation(timeline: Timeline | undefined, team: string, evidence: string) {
  const byKey = new Map(timeline?.stages?.map((step) => [step.stage, step]))
  const stages: Stage[] = routes.map(([key, id, label]) => {
    const step = byKey.get(key)
    const state = step?.state === 'completed' ? 'done' : key === timeline?.current ? 'current' : 'pending'
    const elapsed = step?.duration_ms != null ? duration(step.duration_ms) : '已完成'
    const detail = id === 'team' ? team : id === 'evidence' ? evidence : elapsed
    return { id, label, state, detail, start: step?.start }
  })
  const active = routes.find(([key]) => key === timeline?.current)?.[1] ?? 'team'
  return { stages, active }
}

export function nextSelection(active: Pane, selected: Pane | undefined, follow: boolean) {
  return follow || !selected || !(selected === 'settings' || routes.some(([, id]) => id === selected))
    ? active
    : selected
}
