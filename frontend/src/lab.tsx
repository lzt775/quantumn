import { useState } from 'react'
import { fmt, type Data } from './core'
import { Curve, Table } from './ui'
import { trainers } from './composer'

function Factor({ item: f }: { item: Data }) {
  const max = Math.max(0.000001, ...f.groups.map((g: Data) => Math.abs(g.mean_pct)))
  const metrics = [
    ['有效样本', f.valid + ' / ' + f.total],
    ['覆盖率', fmt(f.coverage, 1) + '%'],
    ['时序 IC', fmt(f.ic, 3)],
    ['Rank IC', fmt(f.rank_ic, 3)],
    ['滚动 ICIR', fmt(f.icir, 3)],
  ]
  return (
    <>
      <div className="lab-stats">
        {metrics.map(([key, value]) => (
          <div key={key}>
            <small>{key}</small>
            <b>{value}</b>
          </div>
        ))}
      </div>
      <small>
        缺失 {f.missing} · 不同取值 {f.unique} · 箱线图异常值 {f.outliers}（保留）{' '}
        {f.peer && ' · 相关性最高 ' + f.peer + ' |r| = ' + fmt(f.similarity, 3)}
      </small>
      {f.unique < 2 && <p className="warning">训练期取值不足两种，无法判断相关性。</p>}
      <div className="lab-curves">
        <Curve rows={f.series} field="value" title="因子值 · 有效样本" />
        <Curve
          rows={f.series.filter((r: Data) => Number.isFinite(r.ic))}
          field="ic"
          title="滚动 IC · 20 个有效样本"
        />
      </div>
      {f.groups.length > 0 && (
        <section>
          <h4>按因子值从低到高分组 · 平均目标毛收益</h4>
          {f.groups.map((g: Data, i: number) => (
            <div key={i} className="lab-bar" title={g.range}>
              <span>
                第 {i + 1} 组 · {g.n} 条
              </span>
              <div>
                <i
                  style={{
                    width: (Math.abs(g.mean_pct) * 50) / max + '%',
                    left: g.mean_pct < 0 ? 50 + (g.mean_pct * 50) / max + '%' : '50%',
                    background: g.mean_pct < 0 ? '#b76532' : 'var(--brand)',
                  }}
                />
              </div>
              <b>{fmt(g.mean_pct, 3)}%</b>
            </div>
          ))}
        </section>
      )}
      <small>
        只使用训练期。ICIR 为滚动 IC
        均值除以样本标准差，未年化。相同分位边界合并。分组未计费用，账户结果请看训练与回测。
      </small>
    </>
  )
}
function Models({ lab }: { lab: Data }) {
  const [choice, set] = useState('')
  const current = lab.models.find((m: Data) => m.name === (choice || lab.winner)) || lab.models[0]
  return (
    <>
      {lab.winner && (
        <p>
          按验证期均方根误差最小选择 <b>{trainers[lab.winner]}</b>。扣费收益单独核算，未参与选模。
        </p>
      )}
      <Table
        rows={lab.models.map((m: Data) => ({
          训练器: trainers[m.name] + (m.name === lab.winner ? ' · 入选' : ''),
          样本: m.n,
          '误差 bp': fmt(m.rmse_bp),
          '方向命中 %': fmt(m.hit),
          '基线 %': fmt(m.metrics.baseline_net_pct, 3),
          '扣费收益 %': fmt(m.metrics.portfolio_net_pct, 3),
          '增益 pp': fmt(m.metrics.gain_pp, 3),
          '回撤 %': fmt(m.metrics.max_drawdown_pct),
          '成本 元': fmt(m.metrics.cost_cny),
          触发: m.metrics.triggers,
          成交差异日: m.metrics.changed_days,
        }))}
      />
      <div className="trace-filter">
        {lab.models.map((m: Data) => (
          <button key={m.name} aria-pressed={m === current} onClick={() => set(m.name)}>
            {trainers[m.name]}
          </button>
        ))}
      </div>
      <div className="lab-curves" key={current.name}>
        <Curve rows={current.series} field="prediction" title="预测收益 %" />
        <Curve rows={current.series} field="actual" title="实际目标毛收益 %" />
      </div>
      <Curve
        key={'error-' + current.name}
        rows={current.series}
        field="error"
        title="逐日预测误差 · 预测减实际（百分点）"
      />
      <details>
        <summary>逐日核对 · {current.n} 行</summary>
        <Table
          rows={current.series.map((r: Data) => ({
            日期: r.date,
            '预测 %': fmt(r.prediction, 4),
            '实际 %': fmt(r.actual, 4),
            '误差 pp': fmt(r.error, 4),
          }))}
        />
      </details>
    </>
  )
}
export function Lab({ run, round, coding }: { run: Data; round: number; coding: boolean }) {
  const [workspace, pick] = useState('')
  const [factor, choose] = useState('')
  const labs: Data[] = (run.progress?.labs || []).filter(
    (l: Data) => l.round === round && (coding ? l.factors : l.models).length,
  )
  const lab = labs.find((l) => l.workspace === workspace) || labs[0]
  if (!lab) return null
  const current = lab.factors.find((f: Data) => f.name === factor) || lab.factors[0]
  return (
    <section className="factor-lab">
      <header className="between">
        <h3>{coding ? '训练期因子检验' : lab.winner ? '验证期训练器对照' : '验证期预测表现'}</h3>
        {labs.length > 1 && (
          <select aria-label="选择模型工作区" value={lab.workspace} onChange={(e) => pick(e.target.value)}>
            {labs.map((l) => (
              <option key={l.workspace} value={l.workspace}>
                {l.factors.map((f: Data) => f.name).join('、') || '基础模型'} · {l.workspace.slice(0, 7)}
              </option>
            ))}
          </select>
        )}
      </header>
      {coding ? (
        <>
          <div className="trace-filter">
            {lab.factors.map((f: Data) => (
              <button key={f.name} aria-pressed={current === f} onClick={() => choose(f.name)}>
                {f.name}
              </button>
            ))}
          </div>
          <Factor key={lab.workspace + current.name} item={current} />
        </>
      ) : (
        <>
          {lab.strategies && (
            <section>
              <h4>固定模型 · 仓位规则对照</h4>
              {lab.strategies.rows.every((r: Data) => r.changed_days === 0) && (
                <p className="warning">所有规则都未改变基线成交，无法比较仓位规则的效果。</p>
              )}
              <p>
                {lab.strategies.selected ? '采用第 ' + lab.strategies.selected + ' 个候选' : '保留原规则'}
                。候选须跑赢基线和原规则，且最大回撤不高于原规则。
              </p>
              <Table
                rows={lab.strategies.rows.map((r: Data, i: number) => ({
                  方案: (i ? '候选 ' + i : '原规则') + (i === lab.strategies.selected ? ' · 采用' : ''),
                  '阈值 bp': r.rule.threshold_bp,
                  '上限占比 %': r.rule.size_pct,
                  '分级宽度 bp': r.rule.ramp_bp,
                  '扣费收益 %': fmt(r.portfolio_net_pct, 3),
                  '增益 pp': fmt(r.gain_pp, 3),
                  '回撤 %': fmt(r.max_drawdown_pct, 3),
                  '成本 元': fmt(r.cost_cny),
                  触发: r.triggers,
                  成交差异日: r.changed_days,
                }))}
              />
              <small>
                宽度为 0 时固定减仓，否则按低于阈值的幅度逐步减仓。上限占比按
                {run.protocol_type === 'opening_gap' ? '组合权益的 2%' : '机动仓'}
                计算。下方各训练器统一使用采用的规则。
              </small>
            </section>
          )}
          <Models key={lab.workspace} lab={lab} />
        </>
      )}
    </section>
  )
}
