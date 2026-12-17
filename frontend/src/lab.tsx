import { useState } from 'react'
import { fmt, type Data } from './core'
import { Curve, Table } from './ui'
import { trainers } from './composer'
const modelName = (key: string) =>
  (({ blend: '等权融合', regime: '波动状态切换' }) as Record<string, string>)[key] || trainers[key] || key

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
      {f.validation_total != null && (
        <p className={f.validation_missing ? 'warning' : 'note'}>
          验证期缺值 {f.validation_missing} / {f.validation_total} 天
        </p>
      )}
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
function SearchResults({ s }: { s: Data }) {
  const [view, show] = useState('组合')
  const combos: Data[] = [...s.combinations].sort((a, b) => a.rmse - b.rmse)
  const label = (c: Data) => [...(c.scope === 'base' ? ['基础组'] : []), ...c.names].join(' + ')
  const base = s.combinations[0].rmse
  const span = Math.max(0.001, ...combos.map((c) => Math.abs(base - c.rmse)))
  return (
    <section className="study-view">
      <h3>训练期 · 三折时序检验</h3>
      <div className="lab-stats">
        <div>
          <small>基础特征</small>
          <b>{s.base_count}</b>
        </div>
        <div>
          <small>候选组合</small>
          <b>{combos.length}</b>
        </div>
        <div>
          <small>参数方案</small>
          <b>{s.trials.length}</b>
        </div>
        <div>
          <small>入选模型</small>
          <b>{modelName(s.winner)}</b>
        </div>
      </div>
      <p>
        入选组合　<b>{label(s.selected)}</b>
      </p>
      {!s.selected.names.length && s.quality.length > 0 && (
        <p className="warning">新增因子没有进入最终组合，以下模型结果只代表基础特征。</p>
      )}
      {s.unavailable_dates?.length > 0 && (
        <p className="warning">
          验证期有 {s.unavailable_dates.length} / {s.valid_total} 天缺少入选因子，按中性预测处理，跳过策略减仓。
        </p>
      )}
      <nav className="trace-filter">
        {['组合', '参数', '融合', '样本'].map((v) => (
          <button key={v} aria-pressed={v === view} onClick={() => show(v)}>
            {v}
          </button>
        ))}
      </nav>
      {view === '组合' && (
        <>
          <small>岭回归筛选 · 与基础组相比，均方根误差减少的基点数。右侧表示改善。</small>
          <div className="study-bars">
            {combos.map((c, i) => (
              <div className="lab-bar" key={i}>
                <span>{label(c)}</span>
                <div>
                  <i
                    style={{
                      width: (Math.abs(base - c.rmse) * 50) / span + '%',
                      left: c.rmse > base ? 50 - ((c.rmse - base) * 50) / span + '%' : '50%',
                      background: c.rmse > base ? '#b76532' : 'var(--brand)',
                    }}
                  />
                </div>
                <b>{fmt(base - c.rmse, 3)}</b>
              </div>
            ))}
          </div>
          <Table
            rows={combos.map((c) => ({
              组合: label(c),
              第一折: fmt(c.errors[0]),
              第二折: fmt(c.errors[1]),
              第三折: fmt(c.errors[2]),
              '合并 RMSE bp': fmt(c.rmse),
            }))}
          />
        </>
      )}
      {view === '参数' && (
        <Table
          rows={s.trials.map((r: Data) => ({
            模型: modelName(r.name),
            参数:
              Object.entries(r.params)
                .map(([k, v]) => k + ' = ' + v)
                .join(' · ') || '默认',
            第一折: fmt(r.errors[0]),
            第二折: fmt(r.errors[1]),
            第三折: fmt(r.errors[2]),
            'RMSE bp': fmt(r.rmse),
            选用: r.chosen ? '是' : '—',
          }))}
        />
      )}
      {view === '融合' && (
        <>
          <Table
            rows={Object.entries<number>(s.losses).map(([name, loss]) => ({
              模型: modelName(name),
              '内部 RMSE bp': fmt(loss, 3),
              入选: name === s.winner ? '是' : '—',
            }))}
          />
          <p>
            {s.regime
              ? 'STD5 高于 ' +
                fmt(s.regime.threshold, 5) +
                ' 时使用' +
                modelName(s.regime.high) +
                '，其余使用' +
                modelName(s.regime.low) +
                '。'
              : '缺少可用波动指标或分组样本不足，未启用状态切换。'}
          </p>
        </>
      )}
      {view === '样本' && (
        <>
          <Table
            rows={s.folds.map((r: Data, i: number) => ({
              折: i + 1,
              训练: r.start + ' 至 ' + r.end,
              检验: r.test_start + ' 至 ' + r.test_end,
            }))}
          />
          {!!s.quality.length && (
            <Table
              rows={s.quality.map((r: Data) => ({
                因子: r.name,
                首折覆盖率: fmt(100 * r.coverage, 1) + '%',
                处理: r.reason || '参与筛选',
              }))}
            />
          )}
        </>
      )}
    </section>
  )
}
function Models({ lab }: { lab: Data }) {
  const [choice, set] = useState('')
  const current = lab.models.find((m: Data) => m.name === (choice || lab.winner)) || lab.models[0]
  return (
    <>
      {lab.winner && (
        <p>
          按{lab.study ? '训练期内部三折' : '验证期'}均方根误差最小选择 <b>{modelName(lab.winner)}</b>
          。扣费收益单独核算，未参与选模。
        </p>
      )}
      <Table
        rows={lab.models.map((m: Data) => ({
          训练器: modelName(m.name) + (m.name === lab.winner ? ' · 入选' : ''),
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
            {modelName(m.name)}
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
  const lab =
    labs.find((l) => l.workspace === workspace) ||
    labs.find((l) => l.workspace === run.experiments?.[round - 1]?.workspace) ||
    labs.find((l) => l.factors.length) ||
    labs[0]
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
          {lab.study && <SearchResults key={lab.workspace} s={lab.study} />}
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
