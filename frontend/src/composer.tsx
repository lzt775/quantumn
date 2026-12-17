import { useEffect, useState } from 'react'
import {
  ArrowUpRight,
  ArrowRight,
  SlidersHorizontal,
  Waypoints,
  Activity,
  Newspaper,
  FlaskConical,
} from 'lucide-react'
import { api, engines, fmt, message, type Data, type Go } from './core'
import { ErrorBox, Modal, Spark } from './ui'

export const modes: Record<string, string> = {
  auto: '自动识别',
  data: '数据查询',
  analysis: '行情分析',
  deep_research: '深度调研',
  experiment: '因子实验',
}
export const reportKinds: Record<string, string> = {
  deep: '深度归因',
  daily: '收盘日报',
  evidence: '数据检查',
  review: '到期复盘',
  compare: '策略对照',
}
export function initial(day?: string) {
  const end = day || new Date(Date.now() - 57600000).toISOString().slice(0, 10)
  return {
    question: '',
    mode: 'auto',
    symbol: '',
    start: new Date(Date.parse(end) - 28 * 86400000).toISOString().slice(0, 10),
    end,
    source: 'auto',
    tools: [] as string[],
    depth: 3,
    report_mode: 'deep',
    debate_rounds: 1,
    risk_rounds: 1,
    rounds: 1,
    planner: 'native',
    trainer: 'official',
    direction: 'bandit',
    validation: 'holdout',
    compare: [] as string[],
    study: false,
    sizing: 'fixed',
    refit_days: 20,
    window_days: 120,
    train_pct: 60,
    valid_pct: 20,
    threshold_bp: 0,
    retain_pct: 50,
    horizon: 1,
    analyst_workers: 3,
    factor_workers: 2,
    use_history: false,
  }
}
export type Draft = ReturnType<typeof initial>
type Props = { draft: Draft; save: (d: Draft) => void; tools: Data[]; go: Go; market: Data }
const quotes: Record<string, string> = { '588170': '科创半导体设备', '588060': '科创 50', '515050': '5G 通信' }
export const trainers: Record<string, string> = {
  official: '默认方案',
  rd: 'RD 选择',
  group: '分组检验',
  linear: '线性回归',
  ridge: '岭回归',
  elastic: '弹性网络',
  logistic: '逻辑回归',
  forest: '随机森林',
  lightgbm: 'LightGBM',
}
export function trainingPlan(d: Draft, plan: Data) {
  const {
    trainer,
    direction,
    validation,
    horizon,
    refit_days,
    window_days,
    train_pct,
    valid_pct,
    threshold_bp,
    retain_pct,
  } = d
  const compare =
    plan.scope?.ticker && (plan.opening_gap || direction === 'factor') && d.compare.length >= 2 ? d.compare : []
  const chosen = compare[0] || (plan.opening_gap && trainer === 'official' ? 'ridge' : trainer)
  const sizing =
    plan.scope?.ticker && (plan.opening_gap || direction === 'factor') && d.sizing !== 'fixed'
      ? { sizing: d.sizing }
      : {}
  const study = d.study && compare.length >= 2 ? { study: true } : {}
  if (plan.opening_gap) return { direction: 'factor', trainer: chosen, compare, ...sizing, ...study }
  const split = chosen === 'official' ? 'holdout' : validation
  return {
    direction,
    trainer: chosen,
    ...sizing,
    ...study,
    compare,
    validation: split,
    ...(split !== 'holdout' ? { refit_days, ...(split === 'expanding' ? {} : { window_days }) } : {}),
    ...(plan.scope?.ticker ? { horizon, train_pct, valid_pct, threshold_bp, retain_pct } : {}),
  }
}
function choices(list: Record<string, string>) {
  return Object.entries(list).map(([key, label]) => (
    <option key={key} value={key}>
      {label}
    </option>
  ))
}
function payload(d: Draft, engine?: string) {
  const {
    question,
    mode,
    symbol,
    start,
    end,
    depth,
    report_mode,
    debate_rounds,
    risk_rounds,
    planner,
    rounds,
    use_history,
  } = d
  const experiment = mode === 'experiment' || engine === 'rd'
  return {
    question: question.trim(),
    mode,
    symbol: symbol.trim(),
    start,
    end,
    depth,
    tools: ['data', 'deep_research'].includes(mode) ? d.tools : [],
    source: mode === 'data' ? d.source : 'auto',
    ...(['analysis', 'auto'].includes(mode) ? { report_mode, debate_rounds, risk_rounds } : {}),
    ...(experiment ? { planner, rounds, use_history } : {}),
  }
}

function Settings({
  draft,
  save,
  tools,
  close,
  plan,
}: {
  draft: Draft
  save: Props['save']
  tools: Data[]
  close: () => void
  plan?: Data
}) {
  const [d, set] = useState(draft)
  const field = (key: keyof Draft, label: string, type = 'number', max?: number, min = 1) => (
    <label>
      {label}
      <input
        type={type}
        value={String(d[key])}
        required={type !== 'text'}
        min={type === 'number' ? (key === 'depth' ? 0 : min) : undefined}
        step={['retain_pct', 'threshold_bp'].includes(key) ? 'any' : undefined}
        max={max}
        onChange={(e) => set({ ...d, [key]: type === 'number' ? Number(e.target.value) : e.target.value })}
      />
    </label>
  )
  const select = (key: keyof Draft, label: string, items: Record<string, string>) => (
    <label>
      {label}
      <select value={String(d[key])} onChange={(e) => set({ ...d, [key]: e.target.value })}>
        {choices(items)}
      </select>
    </label>
  )
  const trial = d.mode === 'experiment' || plan?.engine === 'rd'
  const canCompare = plan?.scope?.ticker && (plan.opening_gap || d.direction === 'factor')
  const comparing = canCompare && d.compare.length > 0
  const tool = tools.find((t) => t.id === d.tools[0])
  return (
    <Modal close={close} title="研究设置">
      <form
        onSubmit={(e) => {
          e.preventDefault()
          save(d)
          close()
        }}
      >
        <div className="fields">
          {field('symbol', '标的代码（留空从问题识别）', 'text')}
          {!trial && (
            <>
              {field('start', '开始日期', 'date')}
              {field('end', '截止日期', 'date')}
              {d.mode !== 'deep_research' && field('depth', '持仓下钻数量', 'number', 10)}
            </>
          )}
        </div>
        {trial && (
          <>
            <h3>实验配置</h3>
            <p>账户 ETF 选「仅因子」可对照多个训练器，并在冻结候选后独立评估后段。并发数设为 1 即串行执行。</p>
            <div className="fields">
              {select('planner', '补查方式', { native: 'RD 自主查数', deepagents: 'Deep Agents' })}
              {field('rounds', '探索轮数')}
              {field('analyst_workers', '分析师并发数', 'number', 7)}
              {field('factor_workers', '因子并发数', 'number', 8)}
              {plan?.opening_gap ? (
                <p>竞价专项采用因子研究，按当日收盘验证，默认使用岭回归。</p>
              ) : (
                select('direction', '研究方向', {
                  bandit: '自动调度',
                  llm: '模型选择',
                  factor: '仅因子',
                  model: '仅模型',
                  random: '随机探索',
                })
              )}
              {!comparing && select('trainer', '训练方式', trainers)}
              {!plan?.opening_gap &&
                (comparing || d.trainer !== 'official') &&
                select('validation', '验证方式', {
                  holdout: '固定区间',
                  expanding: '扩展窗口',
                  rolling: '滚动窗口',
                  rd: 'RD 选择',
                })}
              {!plan?.opening_gap && (comparing || d.trainer !== 'official') && d.validation !== 'holdout' && (
                <>
                  {field('refit_days', '每隔多少交易日重训', 'number', 252)}
                  {d.validation !== 'expanding' &&
                    field('window_days', '滚动窗口（交易日）', 'number', 2520, 20)}
                </>
              )}
            </div>
            {canCompare && (
              <fieldset className="lab-choice">
                <legend>同一组因子 · 多训练器对照</legend>
                <p>勾选至少两种，共用相同时间窗口。默认按验证期预测误差选模型，清空恢复单模型。</p>
                <div>
                  {Object.keys(trainers)
                    .slice(2)
                    .map((k) => (
                      <label key={k}>
                        <input
                          type="checkbox"
                          checked={d.compare.includes(k)}
                          onChange={(e) =>
                            set({
                              ...d,
                              compare: e.target.checked ? [...d.compare, k] : d.compare.filter((x) => x !== k),
                            })
                          }
                        />
                        {trainers[k]}
                      </label>
                    ))}
                </div>
                {d.compare.length === 1 && <small>请再选择一种训练器</small>}
                {d.compare.length >= 2 && (
                  <>
                    <label className="check">
                      <input
                        type="checkbox"
                        checked={d.study}
                        onChange={(e) => set({ ...d, study: e.target.checked })}
                      />
                      多因子组合研究 · 逐日复算、三折调参与模型融合
                    </label>
                    <small>
                      开启后只用训练期内部样本选因子和模型。最多比较 5
                      个新增因子的所有组合，再看验证期表现。训练耗时会增加。
                    </small>
                  </>
                )}
              </fieldset>
            )}
            {canCompare && (
              <>
                {select('sizing', '仓位规则', {
                  fixed: '沿用原规则',
                  compare: '对照固定减仓与分级减仓',
                  rd: 'RD 根据本轮证据设计规则',
                })}
                {d.sizing !== 'fixed' && (
                  <small>
                    {d.sizing === 'rd'
                      ? '每轮额外调用一次模型，预登记最多三条规则。'
                      : '对比原规则、留出 20 基点缓冲和分级减仓。'}
                    使用同一组预测，只有验证期扣费增益为正、优于原规则且回撤不增加时才替换。
                    {plan.opening_gap
                      ? '仍仅在高开且预测为负时减仓，最多卖出组合权益的 2%。'
                      : '只调整机动仓。'}
                  </small>
                )}
              </>
            )}
            {plan?.scope?.ticker && !plan.opening_gap && (
              <>
                <h3>时间划分与机动仓</h3>
                <div className="fields">
                  {field('horizon', '预测交易日', 'number', 60)}
                  {field('train_pct', '训练占比 %', 'number', 90, 10)}
                  {field('valid_pct', '验证占比 %', 'number', 60, 5)}
                  {field('threshold_bp', '减仓阈值（基点）', 'number', 10000, -10000)}
                  {field('retain_pct', '触发后保留机动仓 %', 'number', 100, 0)}
                </div>
                <small>
                  后段占比 {100 - d.train_pct - d.valid_pct}% · 预测收益低于阈值时调整机动仓，底仓保留。1 基点 =
                  0.01%。
                </small>
              </>
            )}
            <label className="check">
              <input
                type="checkbox"
                checked={d.use_history}
                onChange={(e) => set({ ...d, use_history: e.target.checked })}
              />
              参考同范围、同预测期限的历史研究
            </label>
          </>
        )}
        {(plan?.engine === 'trading' || d.mode === 'analysis') && (
          <>
            <h3>账户 ETF 报告</h3>
            <div className="fields">
              {select('report_mode', '报告类型', reportKinds)}
              {d.report_mode === 'deep' && (
                <>
                  {field('debate_rounds', '多空辩论轮数')}
                  {field('risk_rounds', '风险评审轮数')}
                </>
              )}
            </div>
          </>
        )}
        {['deep_research', 'data'].includes(d.mode) && (
          <>
            <div className="between">
              <h3>可用数据集</h3>
              <button type="button" onClick={() => set({ ...d, tools: [], source: 'auto' })}>
                恢复自动
              </button>
            </div>
            <p>未选择时由系统自动匹配。单独查询一个数据集时可指定来源。</p>
            {d.mode === 'data' &&
              tool &&
              d.tools.length === 1 &&
              select('source', '数据来源', {
                auto: '自动',
                ...Object.fromEntries(tool.sources.map((s: string) => [s, s])),
              })}
            <div className="fields">
              {tools.map((t) => (
                <label key={t.id} className="check" title={t.note}>
                  <input
                    type="checkbox"
                    checked={d.tools.includes(t.id)}
                    onChange={(e) =>
                      set({
                        ...d,
                        source: 'auto',
                        tools: e.target.checked ? [...d.tools, t.id] : d.tools.filter((x) => x !== t.id),
                      })
                    }
                  />
                  {t.title}
                </label>
              ))}
            </div>
          </>
        )}
        <footer>
          <button
            className="primary"
            disabled={
              trial &&
              ((comparing && d.compare.length === 1) ||
                !!(plan?.scope?.ticker && !plan.opening_gap && d.train_pct + d.valid_pct >= 100))
            }
          >
            应用设置
          </button>
        </footer>
      </form>
    </Modal>
  )
}

export function Composer({ draft: d, save, tools, go, market }: Props) {
  const [settings, show] = useState(false),
    [pending, wait] = useState(false)
  const [preview, set] = useState<{ draft: Draft; plan?: Data; error?: string }>()
  const plan = preview?.draft === d ? preview.plan : undefined
  useEffect(() => {
    if (!d.question.trim()) return
    let alive = true
    const timer = setTimeout(async () => {
      try {
        let plan = await api('/api/research/plan', payload(d))
        if (
          plan.engine === 'rd' &&
          d.mode === 'auto' &&
          (d.planner !== 'native' || d.rounds !== 1 || d.use_history)
        )
          plan = await api('/api/research/plan', payload(d, 'rd'))
        if (alive) set({ draft: d, plan })
      } catch (e) {
        if (alive) set({ draft: d, error: message(e) })
      }
    }, 260)
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [d])
  async function submit() {
    if (!plan || pending) return
    wait(true)
    try {
      const body: Data = payload(d, plan.engine)
      if (plan.engine === 'rd') {
        const { analyst_workers, factor_workers } = d
        Object.assign(body, {
          analyst_workers,
          factor_workers,
          training: trainingPlan(d, plan),
        })
      }
      const job = await api('/api/research/jobs', body)
      go(
        plan.engine === 'rd'
          ? { run: job.mode + '/' + job.run_id }
          : { task: plan.engine, id: job.investigation || job.id },
      )
    } catch (e) {
      set({ draft: d, plan, error: message(e) })
    } finally {
      wait(false)
    }
  }
  const example = (mode: string, question: string) =>
    save({ ...d, mode, question, tools: [], source: 'auto', symbol: '' })
  const daily = (code: string) => example('auto', '查询 ' + code + ' 最近的日线行情和折溢价')
  return (
    <>
      <section className="composer">
        <form
          onSubmit={(e) => {
            e.preventDefault()
            void submit()
          }}
        >
          <textarea
            aria-label="研究问题"
            placeholder="输入标的和研究问题，例如高开幅度能否预测日内回落？"
            rows={3}
            disabled={pending}
            maxLength={1200}
            value={d.question}
            onChange={(e) => save({ ...d, question: e.target.value })}
          />
          <div className="between">
            <div className="flex">
              <label className="mode">
                <Waypoints />
                <select
                  aria-label="任务类型"
                  value={d.mode}
                  onChange={(e) => save({ ...d, mode: e.target.value, source: 'auto' })}
                >
                  {choices(modes)}
                </select>
              </label>
              <button type="button" onClick={() => show(true)}>
                <SlidersHorizontal />
                研究设置
              </button>
              <small>
                {plan?.engine === 'rd' || d.mode === 'experiment'
                  ? d.rounds +
                    ' 轮 · ' +
                    (plan && trainingPlan(d, plan).compare.length
                      ? d.compare.length + ' 种训练器对照'
                      : trainers[plan ? trainingPlan(d, plan).trainer : d.trainer])
                  : d.start.slice(5) + ' 至 ' + d.end.slice(5)}
              </small>
            </div>
            <button className="primary" disabled={!plan || pending}>
              {pending
                ? '提交中…'
                : (
                    {
                      tools: '运行查询',
                      trading: '生成报告',
                      rd: '开始实验',
                      deepagents: '开始调研',
                    } as Record<string, string>
                  )[plan?.engine] || '开始研究'}
              <ArrowRight />
            </button>
          </div>
        </form>
        {d.question.trim() && (
          <section className="preview" aria-live="polite">
            {plan ? (
              <>
                <div className="between">
                  <b>
                    {plan.symbol} · {engines[plan.engine]}
                  </b>
                  <small>
                    {plan.engine === 'tools' || plan.uses_model === false ? '无需模型' : '可能调用模型'}
                  </small>
                </div>
                <p>{plan.steps.join('　→　')}</p>
                <small>
                  {plan.note} {d.mode === 'data' && d.source !== 'auto' ? ' · ' + d.source : ''}
                </small>
              </>
            ) : preview?.draft !== d ? (
              '正在识别任务…'
            ) : null}
            <ErrorBox error={preview?.draft === d ? preview.error : undefined} />
          </section>
        )}
      </section>
      <div className="examples flex">
        <button onClick={() => daily('588170')}>
          <Activity />
          行情与折溢价
        </button>
        <button
          onClick={() =>
            example('deep_research', '调查 588170 的持仓、主要供应商和客户，区分匿名披露与列明名称。')
          }
        >
          <Newspaper />
          半导体产业链
        </button>
        <button
          onClick={() =>
            example('experiment', '研究 588170 高开后，哪些日子应保留机动仓？对照逢高开减仓，比较扣费收益。')
          }
        >
          <FlaskConical />
          高开减仓因子
        </button>
      </div>
      {settings && <Settings draft={d} plan={plan} tools={tools} save={save} close={() => show(false)} />}
      <div className="between section-head">
        <h2>市场跟踪</h2>
        <small>本地收盘快照</small>
      </div>
      <div className="quotes">
        {Object.entries<Data>(market)
          .reverse()
          .map(([code, info]) => {
            const rows = info.rows || [],
              last = rows.at(-1),
              prev = rows.at(-2),
              change = prev?.close ? (last.close / prev.close - 1) * 100 : NaN
            const color = change > 0 ? '#c94853' : change < 0 ? '#00836c' : '#74859b'
            return (
              <button
                key={code}
                onClick={() => daily(code)}
                title={'查询 ' + code + ' · 跟踪指数 ' + info.index}
              >
                <span className="between">
                  <b>{quotes[code] || code}</b>
                  <ArrowUpRight />
                </span>
                <small>
                  {code} · {last?.date || '待同步'}
                </small>
                <div className="price">
                  <strong>{fmt(last?.close, 3)}</strong>
                  <span style={{ color }}>
                    {Number.isFinite(change) ? (change > 0 ? '+' : '') + fmt(change) + '%' : '—'}
                  </span>
                  <Spark values={rows.map((r: Data) => r.close)} color={color} />
                </div>
              </button>
            )
          })}
      </div>
    </>
  )
}
