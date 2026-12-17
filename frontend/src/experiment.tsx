import { useMemo, useState } from 'react'
import { Lab } from './lab'
import { Session, type Config } from './session'
import { duration, navigation, nextSelection } from './navigation'
import { Workflow } from './workflow'
import { performanceData } from './charts'
import { Performance } from './performance'
import { Measures } from './measures'
import { Team, Evidence, rolesFor, roleState } from './evidence'
import { api, labels, message, roleNames, stamp, time, fmt, type Data, type Go } from './core'
import { Formula, Raw, Reading, Inline, Table, ErrorBox } from './ui'

const recovery: Record<string, string[]> = {
  '0_direct_exp_gen': ['假设', '从编写继续', '沿用团队调查与假设，重新编写和校验因子。'],
  '1_coding': ['代码', '从训练继续', '沿用已校验代码，重新训练，不读取中断时的半成品。'],
  '2_running': ['训练与回测', '从评审继续', '复用已有预测、成交和账本，只补评审和归档。'],
  '3_feedback': ['研究评审', '从归档继续', '保留已有评审，补齐归档及适用的后段评估。'],
  '4_record': ['轮次记录', '补完评估与导出', '复用完整轮次，重新导出结果。适用时重做冻结后评估。'],
}
function Resume({ run, go }: { run: Data; go: Go }) {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [n, count] = useState(1)
  const stage = run.timeline?.resume_stage,
    saved = run.checkpoint_round,
    batch = run.saved_query_batches && !saved
  const manager = run.can_recheck_manager && !stage && !saved && !batch
  const design = run.can_resume_design && !stage && !saved && !batch
  if (
    run.mode !== 'fin_quant' ||
    run.can_stop ||
    run.can_resume ||
    (!stage && !saved && !batch && !manager && !design)
  )
    return null
  const point = recovery[stage]
  async function submit() {
    setBusy(true)
    setError('')
    const source = design
      ? { design_from: run.id }
      : manager
        ? { recheck_trading_from: run.id }
        : stage
          ? { resume_from: run.id, resume_stage: stage }
          : batch
            ? { research_from: run.id }
            : { resume_from: run.id, rounds: n }
    try {
      const job = await api('/api/rd/jobs', { mode: 'fin_quant', ...source })
      go({ run: job.mode + '/' + job.run_id })
    } catch (e) {
      setError(message(e))
      setBusy(false)
    }
  }
  return (
    <div className="continue">
      <div>
        <b>
          {design
            ? '复用已完成的 Trading 调查、RD 回执和已登记仓位规则'
            : manager
              ? '沿用已查证据，重审经理提案、交易和风险意见'
              : stage
                ? '第 ' + run.timeline.round + ' 轮 · 已保存' + point[0]
                : batch
                  ? '已保存 ' + run.saved_query_batches + ' 批查数'
                  : '已归档 ' + saved + ' 轮'}
        </b>
        <small>
          {point?.[2]} 在新实验中继续，保留原记录。
          {['3_feedback', '4_record'].includes(stage) ? '无需再次调用研究模型。' : '可能调用模型并产生费用。'}
        </small>
      </div>
      {!stage && !batch && !manager && !design && (
        <label className="flex">
          追加轮数
          <input type="number" min="1" value={n} onChange={(e) => count(Number(e.target.value))} />
        </label>
      )}
      <button className="primary" disabled={busy || !Number.isInteger(n) || n < 1} onClick={submit}>
        {point?.[1] ||
          (design ? '从假设生成继续' : manager ? '从经理复核继续' : batch ? '继续查数' : '继续研究')}
      </button>
      <ErrorBox error={error} />
    </div>
  )
}

function Hypothesis({ tasks, proposal }: { tasks: Data[]; proposal?: Data }) {
  const [index, set] = useState(0)
  const task = tasks[index] || tasks[0]
  const description = task?.description?.split('\n登记表达式：')[0]
  const expression = task?.expression || task?.description?.match(/\n登记表达式：([^\n]+)/)?.[1]
  const names: Record<string, string> = {
    amt_ratio_20: '成交额比率',
    amt_decay_20: '成交额衰减',
    gap_z_20: '缺口标准化',
    gap_vol_z_20: '波动率调整缺口',
    gap_breakout_1: '前高突破幅度',
  }
  return (
    <section className="hypothesis">
      {task && (
        <>
          <div className="between">
            <h3>候选因子</h3>
            <small>
              {index + 1} / {tasks.length}
            </small>
          </div>
          <nav className="tabs">
            {tasks.map((item, i) => (
              <button key={i} aria-pressed={index === i} onClick={() => set(i)}>
                {names[item.name] || item.name}
              </button>
            ))}
          </nav>
          <h3>
            {names[task.name] || task.name} {names[task.name] && <code>{task.name}</code>}
          </h3>
          <p>
            <Inline text={description?.replace(/^\[[A-Za-z /_-]+\]\s*/, '').split('。')[0]} />
          </p>
          {task.formula && <Formula source={task.formula} />}
          {expression && (
            <p>
              逐日复算表达式　<code>{expression}</code>
            </p>
          )}
          <ul>
            {description
              ?.split('。')
              .slice(1)
              .filter(Boolean)
              .map((v: string, i: number) => (
                <li key={i}>
                  <Inline text={v} />
                </li>
              ))}
          </ul>
          <Raw title="因子定义原文" value={task} />
        </>
      )}
      {proposal?.text ? (
        <>
          <h3>本轮假设</h3>
          <Reading text={proposal.text} />
          {proposal.reason && <Raw title="提案理由" value={proposal.reason} />}
        </>
      ) : (
        !task && <p>还没有登记假设。</p>
      )}
    </section>
  )
}

function Review({ run, n, review, experiment }: { run: Data; n: number; review: Data; experiment?: Data }) {
  const frozen = run.frozen_evaluation?.round === n ? run.frozen_evaluation : undefined
  const actual = experiment?.holdout
  const current = experiment?.account
  const phase = run.review_period === 'valid' ? '开发验证期' : '评估期'
  const periods = run.periods || {}
  const verdict = experiment?.metrics === '' ? '无有效回测结果' : review.decision ? '评审采纳' : '评审未采纳'
  return (
    <article className="rd-review">
      <header className="between">
        <h3>
          第 {n} 轮 · {verdict}
        </h3>
        {experiment?.archive_url && (
          <a download href={experiment.archive_url}>
            下载本轮归档 ↓
          </a>
        )}
      </header>
      {current && (
        <div className="rd-verdicts">
          {[
            [phase, current, experiment?.verification, periods[run.review_period || 'test']],
            ...(actual
              ? [
                  [
                    frozen?.developer_accepted === false ? '后段诊断 · 未采纳' : '冻结后评估',
                    actual,
                    experiment?.holdout_status,
                    frozen?.period,
                  ],
                ]
              : []),
          ].map(([title, result, check, range]) => (
            <section key={title}>
              <small>
                {title} · {range?.join(' — ')}
              </small>
              <b>
                {check}{' '}
                {Number.isFinite(result.gain_pp)
                  ? (result.gain_pp > 0 ? '+' : '') + fmt(result.gain_pp, 3) + ' 个百分点'
                  : ''}
              </b>
              <small>
                扣费收益 {fmt(result.portfolio_net_pct, 3)}%　基线 {fmt(result.baseline_net_pct, 3)}%
              </small>
              <small>
                成交差异 {result.changed_days ?? '—'} 天　成本 {fmt(result.cost_cny)} 元
              </small>
            </section>
          ))}
        </div>
      )}
      {actual && review.decision && !(actual.gain_pp > 0) && (
        <p className="warning">评审在开发阶段采纳了候选，冻结后的账户没有跑赢基线。</p>
      )}
      {run.review_period === 'valid' && !actual && (
        <small>
          {frozen
            ? '等待导出后段数据'
            : run.frozen_evaluation
              ? '本轮未选作冻结候选。'
              : run.freeze_status === 'failed'
                ? '后段评估未完成，开发期结果仍可查看。'
                : '本轮尚无独立后段结果。'}
        </small>
      )}
      {(
        [
          ['reason', '评审理由'],
          ['observations', '关键观察'],
          ['hypothesis_evaluation', '假设检验'],
          ['new_hypothesis', '下一轮建议'],
        ] as const
      ).map(
        ([key, title]) =>
          typeof review[key] === 'string' &&
          review[key].trim() && (
            <section key={key}>
              <h4>{title}</h4>
              <Reading text={review[key]} />
            </section>
          ),
      )}
      <Raw value={review} title="评审原文" />
    </article>
  )
}

function Memory({ run, go, n }: { run: Data; go: Go; n: number }) {
  const t = run.timeline || {},
    saved =
      t.checkpoints?.filter((s: Data) => s.round === n).at(-1) ||
      (t.last_saved?.round === n ? t.last_saved : undefined)
  const label = t.stages?.find((s: Data) => s.stage === saved?.stage)?.title
  return (
    <>
      <h3>{saved ? '最近保存 · 第 ' + saved.round + ' 轮 · ' + label : '尚未记录阶段检查点'}</h3>
      {t.round === n && t.resume_stage && <p>{recovery[t.resume_stage]?.[2]}启动时验证检查点签名。</p>}
      {run.experiments?.[n - 1]?.archive_url && (
        <a download href={run.experiments[n - 1].archive_url}>
          下载第 {n} 轮归档 · JSON ↓
        </a>
      )}
      {run.freeze_status && n === (run.frozen_evaluation?.round ?? t.round) && (
        <p className={run.freeze_status === 'failed' ? 'warning' : 'note'}>
          冻结后评估 ·{' '}
          {run.frozen_evaluation
            ? '已完成'
            : run.freeze_status === 'failed' || run.status === 'cancelled'
              ? '未完成，保留开发期评审'
              : '评估中'}
        </p>
      )}
      {t.stages && t.round === n && (
        <Table
          rows={t.stages.map((s: Data) => ({
            阶段: s.title,
            状态: labels[s.state] || s.state,
            开始: time(s.start),
            结束: time(s.end),
            耗时: s.duration_ms != null ? duration(s.duration_ms) : '—',
          }))}
        />
      )}
      {run.resume_from && (
        <button onClick={() => go({ run: 'fin_quant/' + run.resume_from })}>
          来源实验 · {run.resume_from}
        </button>
      )}
      {['research_memory', 'history_evidence'].map((key, i) => (
        <section key={key}>
          <h3>
            {i ? '复用的历史研究' : '本次研究记忆'} · {run[key]?.length || 0}
          </h3>
          {(run[key] || []).map((item: Data, k: number) => (
            <article className="inset" key={k}>
              <div className="between">
                <b>
                  第 {item.round} 轮 ·{' '}
                  {(
                    {
                      pending: '待验证',
                      plan_only: '仅参考设计',
                      accepted: '已采纳',
                      rejected: '未采纳',
                      no_result: '无有效评测',
                    } as Record<string, string>
                  )[item.outcome] || item.outcome}
                </b>
                {item.run_id && (
                  <button onClick={() => go({ run: 'fin_quant/' + item.run_id })}>{item.run_id} ↗</button>
                )}
              </div>
              {item.known_through && <small>参考数据截至 {item.known_through}</small>}
              <Reading text={item.hypothesis || item.plan || ''} />
              {item.next_hypothesis && <p>下一项检验 · {item.next_hypothesis}</p>}
              <Raw title="公式、评测与后续问题" value={item} />
            </article>
          ))}
        </section>
      ))}
      {!!run.experiments?.length && (
        <>
          <h3>各轮评审</h3>
          {run.experiments.map((e: Data, i: number) => (
            <details key={i}>
              <summary>
                第 {i + 1} 轮 · {e.decision ? '已采纳' : '未采纳'}
              </summary>
              {e.reason && <Reading text={e.reason} />}
              {e.account && <Table rows={[e.account]} />}
              {e.metrics && <Raw value={e.metrics} title="完整指标" />}
            </details>
          ))}
        </>
      )}
      {run.frozen_evaluation && (
        <>
          <h3>冻结后评估</h3>
          <Raw value={run.frozen_evaluation} title="冻结评估与成交记录" />
        </>
      )}
      <Raw title="完整研究档案" value={run} />
    </>
  )
}
function Setup({ run }: { run: Data }) {
  const training = run.training_effective || run.training_requested || {}
  return (
    <>
      <h3>研究设置</h3>
      <p>{run.question}</p>
      <Table
        rows={Object.entries<Data>(run.periods || {}).map(([k, v]) => ({
          区间: ({ train: '训练', valid: '验证', test: '评估' } as Record<string, string>)[k] || k,
          开始: v[0],
          结束: v[1],
          交易日: run.period_coverage?.[k]?.sessions,
          高开日: run.period_coverage?.[k]?.high_opens,
        }))}
      />
      <p>
        {run.protocol_type === 'opening_gap'
          ? '竞价专项 · 使用竞价结束时的已知数据预测约 09:35 至收盘的收益。高开且预测为负时最多减仓组合权益的 2%，保留 10% 底仓。'
          : run.training_reason}
      </p>
      <h4>实际配置</h4>
      {run.review_period === 'valid' && (
        <p>
          各轮只评审验证期。{run.validation_end && '含收益结算至 ' + run.validation_end + '。'}
          后段用于冻结后的独立评估。
        </p>
      )}
      {Array.isArray(run.extra_features) && (
        <p className="warning">
          这轮的特征目录被分钟行情覆盖，新增字段没有正常传给研究团队。请以实际工具回执和因子源码为准。
        </p>
      )}
      {!Array.isArray(run.extra_features) && Object.keys(run.extra_features || {}).length > 0 && (
        <>
          <h4>可供因子使用的额外数据</h4>
          <Table
            rows={Object.keys(run.extra_features).map((key) => ({
              字段: '$' + key,
              说明: key.startsWith('peer')
                ? key.slice(4) + ' 最近完整交易日复权收盘价'
                : key === 'uscpievent'
                  ? '美国 CPI 公布事件数'
                  : key === 'usrateevent'
                    ? '美联储利率决议事件数'
                    : run.extra_features[key],
            }))}
          />
          <small>事件按公开时间回建，仅部分覆盖。0 表示归档未匹配，不能推断当天没有事件。</small>
          {run.feature_coverage && (
            <>
              <h4>训练期来源覆盖</h4>
              <Table
                rows={Object.entries<Data>(run.feature_coverage).map(([key, r]) => ({
                  字段: key,
                  来源: r.source,
                  覆盖: r.count + ' / ' + r.total,
                  开始: r.first,
                  结束: r.last,
                  状态: r.reason || '可用',
                }))}
              />
            </>
          )}
        </>
      )}
      <Table rows={Object.entries(training).map(([k, v]) => ({ 参数: k, 取值: v }))} />
      <p>
        并发上限　分析师 {run.workers?.analysts ?? '—'}　因子 {run.workers?.factors ?? '—'}
      </p>
      <Raw value={run.source_versions} title="代码版本" />
      <Raw value={run.research_context} title="研究上下文" />
    </>
  )
}

function Study({ run, live, go }: { run: Data; live: boolean; go: Go }) {
  const [fixed, set] = useState<string>()
  const [roundChoice, pick] = useState<number>()
  const [role, select] = useState('')
  const [link, jump] = useState<{ role: string; index: number }>()
  const [section, choose] = useState(0)
  const [reading, read] = useState(0)
  const timeline = run.timeline
  const current = timeline?.round || run.research_rounds?.at(-1)?.round || 1
  const n = roundChoice ?? current
  const round = run.research_rounds?.find((r: Data) => r.round === n) || {}
  const team = round.trading_team || {}
  const roles = rolesFor(round),
    status = n === current ? run.status : 'completed'
  const done = roles.filter((r) =>
    ['已交稿', '主动弃权', '复核未通过', '部分通过', '部分完成', '仅有事实'].includes(
      roleState(team, r, status),
    ),
  ).length
  const trials: Data[] = run.progress?.events?.filter((x: Data) => x.round === n) || []
  const value = (kind: string) => trials.find((x) => x.kind === kind)?.value
  const tasks: Data[] = value('tasks') || []
  const experiment = run.experiments?.[n - 1]
  const review = experiment?.feedback || value('review') || experiment || round.feedback
  const performance = useMemo(() => {
    const p = run.progress
    if (!p?.labs?.length) return performanceData(run)
    const workspaces = new Set(p.labs.filter((l: Data) => l.round === n).map((l: Data) => l.workspace))
    if (run.experiments?.[n - 1]?.workspace) workspaces.add(run.experiments[n - 1].workspace)
    if (run.frozen_evaluation?.round === n) workspaces.add('frozen_evaluation')
    const subset = (items: Data = {}) =>
      Object.fromEntries(Object.entries(items).filter(([key]) => workspaces.has(key)))
    return performanceData({
      ...run,
      progress: {
        ...p,
        ledgers: subset(p.ledgers),
        accounts: subset(p.accounts),
        recorders: (p.recorders || []).filter((r: Data) => workspaces.has(r.workspace)),
      },
    })
  }, [run, n])
  const roundIds = Array.from(
    new Set<number>([
      current,
      ...(run.research_rounds || []).map((r: Data) => r.round),
      ...(run.progress?.events || []).map((e: Data) => e.round),
    ]),
  ).sort((a, b) => b - a)
  const progress =
    n === current
      ? timeline
      : {
          current: 'record',
          stages: (timeline?.stages || []).map((s: Data) => ({
            ...s,
            state: 'completed',
            start: null,
            duration_ms: null,
          })),
        }
  const { stages, active } = navigation(
    progress,
    roles.length
      ? done + ' / ' + roles.length + ' 个角色 · ' + (round.trading_queries?.length || 0) + ' 次查数'
      : '等待角色分工',
    (round.rd_queries?.length || 0) + ' 次调用',
  )
  const selected = nextSelection(active, fixed as Parameters<typeof nextSelection>[1], !fixed)
  function change(id: string, follow: boolean) {
    jump(undefined)
    set(follow ? undefined : id)
    if (follow) pick(undefined)
    else pick(n)
  }
  function resetRole(id: string) {
    select(id)
    choose(0)
    read(0)
    set('team')
    pick(n)
  }
  return (
    <>
      <div className="between">
        <small>
          {run.strategy_mode === 'joint' ? '联合研究' : '研究档案'}　·　已归档 {run.experiments?.length || 0} /{' '}
          {run.rounds || 1} 轮
        </small>
        {roundIds.length > 1 && (
          <select
            aria-label="选择轮次"
            value={n}
            onChange={(e) => {
              pick(Number(e.target.value))
              set(selected)
              jump(undefined)
              resetRole('')
            }}
          >
            {roundIds.map((i) => (
              <option key={i} value={i}>
                第 {i} 轮
              </option>
            ))}
          </select>
        )}
      </div>
      <Workflow
        id={run.id}
        round={n}
        live={live && run.status === 'running'}
        active={active}
        stages={stages}
        status={status}
        selected={selected}
        follow={!fixed}
        change={change}
        workers={run.workers}
        roles={(team.active_roles || []).map((r: string) => roleNames[r] || r)}
        performance={performance}
        factors={tasks.map((t) => t.name)}
        entries={(run.progress?.factors || []).filter((e: Data) => e.round === n)}
      />
      <div className="stage-content" data-view={selected} key={n}>
        {selected === 'coding' && run.progress?.checks?.[n]?.length > 0 && (
          <section className="factor-lab">
            <h3>登记表达式与代码逐日核对</h3>
            {run.progress.checks[n].map((check: Data) => (
              <div key={check.name} className={check.passed ? 'note' : 'warning'}>
                <b>
                  {check.name} · {check.passed ? '复算一致' : '已排除'}
                </b>
                <p>
                  <code>{check.expression}</code>
                </p>
                <small>
                  {check.reason} {check.mismatches != null && '差异 ' + check.mismatches + ' 天'}
                  {check.first && ' · 首次差异 ' + check.first}{' '}
                  {check.valid && ' · 验证有效 ' + check.valid.valid + ' / ' + check.valid.total}
                </small>
              </div>
            ))}
          </section>
        )}
        {(selected === 'coding' || selected === 'charts') && (
          <Lab run={run} round={n} coding={selected === 'coding'} key={selected} />
        )}
        {selected === 'team' && (
          <Team
            round={round}
            status={status}
            role={role}
            select={resetRole}
            open={(v) => {
              select(v.role)
              jump(v)
              pick(n)
              set('evidence')
            }}
            section={section}
            choose={(i) => {
              choose(i)
              read(0)
            }}
            reading={reading}
            read={read}
          />
        )}
        {selected === 'evidence' && (
          <Evidence status={status} round={round} link={link} back={() => change('team', false)} />
        )}
        {selected === 'progress' && <Hypothesis tasks={tasks} proposal={value('proposal')} />}
        {selected === 'progress' && round.sizing_rules?.length > 0 && (
          <>
            <h4>预登记仓位规则</h4>
            <Table
              rows={round.sizing_rules.map((rule: Data) => ({
                依据: rule.rationale,
                '阈值 bp': rule.threshold_bp,
                '减仓上限占比 %': rule.size_pct,
                '分级宽度 bp': rule.ramp_bp,
              }))}
            />
          </>
        )}
        {selected === 'charts' && (
          <>
            <Measures
              text={value('metrics') || experiment?.metrics}
              auction={run.protocol_type === 'opening_gap'}
            />
            <Raw title="训练记录与参数" value={run.progress?.recorders || []} />
          </>
        )}
        {selected === 'review' &&
          (review ? (
            <>
              <Review review={review} run={run} n={n} experiment={experiment} />
              <Performance report={performance} review={true} />
            </>
          ) : (
            <p>还没有研究评审。完成训练与回测后会显示采纳决定和理由。</p>
          ))}
        {selected === 'memory' && <Memory run={run} go={go} n={n} />}
        {selected === 'settings' && <Setup run={run} />}
      </div>
    </>
  )
}

function SavedResults({ run, url }: { run: Data; url: string }) {
  return (
    <>
      {run.expression && (
        <>
          <h3>登记公式</h3>
          <Formula source={run.expression} />
        </>
      )}
      {run.mode === 'replay' && (
        <>
          <p>差异行 · {run.mismatches ?? '—'}</p>
          <Table rows={Object.entries(run.rows || {}).map(([key, n]) => ({ 样本: key, 行数: n }))} />
        </>
      )}
      {run.registered_at && <p>公式登记时间 · {stamp(run.registered_at)}</p>}
      {run.decision?.assessment && (
        <>
          <h3>开发期选择 · {run.decision.selected || '弃权'}</h3>
          <Reading text={String(run.decision.assessment)} />
        </>
      )}
      {run.independent?.assessment && <Raw title="回测后风险复核" value={run.independent.assessment} />}
      {Object.entries({ development: '开发期', validation: '验证期' }).map(([k, title]) =>
        run[k]?.length ? (
          <section key={k}>
            <h3>{title}</h3>
            <Table rows={run[k]} />
          </section>
        ) : null,
      )}
      {run.trading_evidence?.reports?.map((r: Data) => (
        <a key={r.id} href={'/?report=' + encodeURIComponent(r.id) + '&ticker=' + r.ticker}>
          {r.ticker} · {r.as_of} 原报告　
        </a>
      ))}
      {run.candidates?.map((c: Data) => {
        const root = url + '/rounds/' + c.id.slice(1) + '/'
        return (
          <section className="inset" key={c.id}>
            <h3>{c.id} · 登记公式</h3>
            {c.expression && <Formula source={c.expression} />}
            {c.hypothesis && <Reading text={c.hypothesis} />}
            {c.trading_idea && <Raw title="研究经理的提案" value={c.trading_idea} />}
            <Raw title="推理与证据" value={c} />
            <div className="flex">
              <a href={root + 'plan'}>登记记录</a>
              {c.has_rd_queries && <a href={root + 'rd_queries'}>查数记录</a>}
              {run.ideas?.[c.id] && <a href={root + 'trading'}>分析原文</a>}
            </div>
          </section>
        )
      })}
      {run.files?.includes('chart') && (
        <img style={{ maxWidth: '100%' }} alt="模拟净值与回撤" src={url + '/files/chart'} />
      )}
      <Raw value={run} title="实验记录" />
    </>
  )
}

export function Experiment({ path, go, refresh }: { path: string; go: Go; refresh: () => void }) {
  const [state, update] = useState<{ run: Data; live: boolean }>()
  const config = useMemo<Config>(
    () => ({
      url: '/api/rd/runs/' + path,
      labels,
      api,
      back: () => go({ page: 'library' }),
      refresh,
      display: (run, live) => update({ run, live }),
    }),
    [path],
  )
  const run = state?.run
  return (
    <section id="lab">
      <Session config={config} />
      {run && (
        <>
          <h2 className="question-title">
            {run.question?.split(/(?<=[。？])/)[0] || run.market || '研究详情'}
          </h2>
          {(run.error || run.abstention_reason) && <ErrorBox error={run.error || run.abstention_reason} />}
          <Resume run={run} go={go} />
          <section className="sheet">
            {run.mode === 'fin_quant' ? (
              <Study run={run} live={!!state?.live} go={go} />
            ) : (
              <SavedResults run={run} url={config.url} />
            )}
            {run.files?.map((f: string) => (
              <a key={f} href={config.url + '/files/' + f} download>
                下载 {f}　
              </a>
            ))}
          </section>
        </>
      )}
    </section>
  )
}
