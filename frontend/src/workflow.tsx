import { useEffect, useState } from 'react'
import './workflow.css'
import { Performance, type Report } from './performance'

import type { Stage } from './navigation'

export type FactorEvent = {
  name: string
  at: string
  phase: string
  status: string
  code?: string
  feedback?: string
  error?: string
  rows?: number
  valid?: number
}
export type Props = {
  performance: Report
  id: string
  round: number
  status: string
  live: boolean
  stages: Stage[]
  active: string
  selected: string
  follow: boolean
  change: (id: string, follow: boolean) => void
  factors: string[]
  entries: FactorEvent[]
  workers?: { analysts: number; factors: number }
  roles: string[]
}
const phases: Record<string, string> = {
  implement: '生成代码',
  evaluate: '校验',
  execute: '执行计算',
  format: '格式与数值',
  review: '逻辑评审',
  judge: '综合判断',
}
const results: Record<string, string> = {
  done: '完成',
  rejected: '未通过',
  skipped: '跳过',
  error: '异常',
  empty: '无结果',
}
const statusNames: Record<string, string> = {
  cancelled: '已中断',
  failed: '失败',
  paused: '已暂停',
  stopping: '停止中',
  completed: '已结束',
  queued: '排队中',
}
function elapsed(start: string, now: number) {
  const s = Math.max(0, Math.floor((now - Date.parse(start)) / 1000))
  return Number.isFinite(s) ? Math.floor(s / 60) + ' 分 ' + (s % 60) + ' 秒' : ''
}
function FactorView({ factors, entries, live, status, now }: Props & { now: number }) {
  const [name, setName] = useState('')
  const selected = factors.includes(name) ? name : factors[0]
  const log = entries.filter((e) => e.name === selected)
  const execution = log.filter((e) => e.phase === 'execute' && e.rows !== undefined).at(-1)
  const code = log.filter((e) => e.code).at(-1)?.code
  const decision = log.filter((e) => e.feedback).at(-1)
  if (!factors.length) return <p>还没有登记编写任务。</p>
  return (
    <section className="wf-factors">
      <div className="wf-task-list">
        {factors.map((f) => {
          const event = entries.filter((e) => e.name === f).at(-1)
          return (
            <button key={f} aria-pressed={selected === f} onClick={() => setName(f)}>
              <b>{f}</b>
              <small>
                {event
                  ? (phases[event.phase] || event.phase) +
                    ' · ' +
                    (results[event.status] ||
                      (live ? elapsed(event.at, now) : statusNames[status] || '最后记录'))
                  : '暂无分项记录'}
              </small>
            </button>
          )
        })}
      </div>
      <article>
        <h3>{selected}</h3>
        {execution && (
          <p>
            调试样本 {execution.rows} 行 · 有效 {execution.valid} 行
          </p>
        )}
        {decision?.feedback && <p>{decision.feedback}</p>}
        {!log.length && <p>本轮没有保存分项执行事件，请参考阶段总耗时和假设中的公式。</p>}
        {log.map((e, i) => (
          <div className="wf-event" key={i}>
            <time>
              {new Date(e.at).toLocaleTimeString('zh-CN', { hour12: false, timeZone: 'Asia/Shanghai' })}
            </time>
            <span>{phases[e.phase] || e.phase}</span>
            <span>
              {results[e.status] || '开始'} {e.error}
            </span>
          </div>
        ))}
        {code && (
          <>
            <h4>生成代码</h4>
            <pre>
              <code>{code}</code>
            </pre>
          </>
        )}
      </article>
    </section>
  )
}
export function Workflow(p: Props) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    if (!p.live) return
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [p.live])
  const phase = p.stages.find((s) => s.id === p.active)
  return (
    <div id="workflow">
      <div className="wf-top">
        <div>
          <b>第 {p.round} 轮</b>
          <span>
            {p.live ? '正在执行' : statusNames[p.status] || '最后记录'} · {phase?.label || '准备研究'}
          </span>
        </div>
        <div>
          <button onClick={() => p.change('settings', false)} aria-pressed={p.selected === 'settings'}>
            研究设置
          </button>
          {p.live && (
            <button
              className="wf-follow"
              onClick={() => p.change(p.follow ? p.selected : p.active, !p.follow)}
              aria-pressed={p.follow}
            >
              {p.follow ? '● 自动跟随' : '跟随进度'}
            </button>
          )}
        </div>
      </div>
      <nav className="wf-track" aria-label="研究流程">
        {p.stages.map((s, i) => (
          <button
            key={s.id}
            className={'wf-' + s.state}
            aria-pressed={p.selected === s.id}
            onClick={() => p.change(s.id, false)}
          >
            <span>
              <i>{s.state === 'done' ? '✓' : i + 1}</i>
              {s.label}
            </span>
            <small>
              {s.state === 'current'
                ? p.live
                  ? s.start
                    ? elapsed(s.start, now)
                    : '进行中'
                  : statusNames[p.status] || '最后记录'
                : s.state === 'done'
                  ? s.detail
                  : '待执行'}
            </small>
          </button>
        ))}
      </nav>
      {p.selected === 'team' && (
        <div className="wf-meta">
          {p.stages[0].detail} {p.workers && ' · 并发上限 ' + p.workers.analysts}
          {p.live && p.roles.length > 0 ? ' · 运行中 ' + p.roles.join('、') : ''}
        </div>
      )}
      {(p.selected === 'charts' || p.selected === 'review') && (
        <Performance report={p.performance} review={p.selected === 'review'} />
      )}
      {p.selected === 'coding' && (
        <>
          <div className="wf-meta">
            编写与校验 · {p.factors.length} 个任务 {p.workers && ' · 并发上限 ' + p.workers.factors}
          </div>
          <FactorView {...p} now={now} key={p.round} />
        </>
      )}
    </div>
  )
}
