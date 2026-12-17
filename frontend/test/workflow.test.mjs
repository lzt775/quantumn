import { test } from 'node:test'
import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
import { JSDOM } from 'jsdom'
import { runInContext } from 'node:vm'

const read = (name) => readFileSync(new URL('../../src/quantumn/web/static/' + name, import.meta.url), 'utf8')
const order = ['trading', 'rd_research', 'direct_exp_gen', 'coding', 'running', 'feedback', 'record']
const ids = ['team', 'evidence', 'progress', 'coding', 'charts', 'review', 'memory']
const tick = () => new Promise((resolve) => setTimeout(resolve, 25))
import { watchRun } from '../src/watch.ts'
async function fixture(
  t,
  run,
  route = '?run=fin_quant/test',
  responses = {},
  selector = route ? '.wf-track' : '.record',
) {
  const dom = new JSDOM(read('home.html'), {
    runScripts: 'outside-only',
    pretendToBeVisual: true,
    url: 'http://127.0.0.1:8874/' + route,
  })
  const w = dom.window
  w.scrollTo = () => {}
  w.HTMLElement.prototype.scrollIntoView = () => {}
  w.HTMLDialogElement.prototype.showModal = function () {
    this.open = true
  }
  w.ResizeObserver = class {
    observe() {}
    disconnect() {}
  }
  w.HTMLCanvasElement.prototype.getContext = () => ({
    measureText: (text) => ({ width: String(text).length * 8 }),
  })
  w.TextDecoder = TextDecoder
  w.TextEncoder = TextEncoder
  const posted = []
  const requests = []
  let refresh
  const timer = w.setTimeout.bind(w)
  w.setTimeout = (fn, ms, ...args) => {
    if (ms === 3500) {
      refresh = fn
      return 0
    }
    return timer(fn, ms, ...args)
  }
  w.fetch = async (url, opts) => {
    requests.push(url)
    if (url in responses)
      return { ok: true, text: async () => responses[url], json: async () => responses[url] }
    if (opts?.method === 'POST') posted.push(url)
    const replies = {
      '/api/rd/runs': [run],
      '/api/research/market': {
        series: {
          588170: {
            rows: [
              { date: '2026-01-02', close: 1 },
              { date: '2026-01-03', close: 1.1 },
            ],
          },
        },
      },
      '/api/tools': { tools: [{ id: 'daily', title: '日线', example: '588170', sources: ['auto'] }] },
      '/api/research/plan': {
        engine: 'rd',
        steps: ['Trading', 'RD'],
        scope: { ticker: '588170' },
        opening_gap: true,
      },
    }
    return { ok: true, json: async () => (url.startsWith('/api/rd/runs/') ? run : replies[url] || []) }
  }
  t.after(() => dom.window.close())
  runInContext(read('app.js'), dom.getInternalVMContext(), { filename: 'app.js' })
  const d = w.document
  for (let i = 0; i < 60 && !d.querySelector(selector); i++) await tick()
  assert.ok(d.querySelector(selector), d.body.textContent.slice(0, 400))
  return {
    w,
    d,
    posted,
    requests,
    update: async (next) => {
      run = next
      await refresh()
      await tick()
    },
  }
}
test('a report has a table of contents, rendered math and a link to the correct JSON file', async (t) => {
  const { d } = await fixture(
    t,
    data(),
    '?ticker=588170&report=abc',
    {
      '/api/etf/reports/588170/abc/preview': '# 归因报告\n\n## 估值\n\n$$x=1$$\n\n[完整记录](完整记录.json)',
    },
    '.report math',
  )
  assert.equal(d.querySelectorAll('.toc a').length, 2)
  assert.equal(d.querySelector('.report p a').getAttribute('href'), '/api/etf/reports/588170/abc/json')
})
test('query details paginate data, expose source rows and populate a follow-up without submitting', async (t) => {
  const packet = {
    symbol: 'SH588170',
    tool: 'daily',
    dataset_title: '日线',
    status: 'success',
    window: ['2026-01-01', '2026-06-30'],
    rows: Array.from({ length: 51 }, (_, i) => ({ date: '2026-01-01', close: i + 1 })),
  }
  const { d, posted } = await fixture(
    t,
    data(),
    '?task=tools&id=q',
    {
      '/api/jobs/q': { status: 'completed', result: { evidence: [packet] } },
    },
    'main details summary',
  )
  d.querySelector('main details summary').click()
  for (let n = 0; n < 20 && !d.querySelector('.packet table'); n++) await tick()
  assert.equal(d.querySelectorAll('tbody tr').length, 50)
  d.querySelector('button[aria-label="下一页"]').click()
  await tick()
  assert.equal(d.querySelectorAll('tbody tr').length, 1)
  d.querySelector('.packet button').click()
  await tick()
  assert.match(d.querySelector('textarea').value, /SH588170/)
  assert.ok(!posted.includes('/api/research/jobs'))
})
test('comparison loads the selected strategy table and file link', async (t) => {
  const { d } = await fixture(
    t,
    data(),
    '?comparison=c',
    {
      '/api/comparisons/c': {
        table: [{ period: 'all', net_return: 0.02, variant: 'A' }],
        runs: [{ id: 'sample', summary: { config: { name: 'A' } }, series: [] }],
      },
      '/api/runs/sample/tables/trades?limit=50&offset=0': { total: 1, rows: [{ shares: 40 }] },
    },
    'a[download]',
  )
  assert.match(d.querySelector('main').textContent, /2.00%/)
  assert.equal(d.querySelector('a[download]').getAttribute('href'), '/api/runs/sample/download/trades')
})
function data(current = 'coding') {
  const stages = order.map((stage, i) => ({
    stage,
    state: i < order.indexOf(current) ? 'completed' : current === stage ? 'running' : 'pending',
  }))
  return {
    id: 'test',
    mode: 'fin_quant',
    rounds: 1,
    status: 'running',
    can_stop: true,
    ticker: '588170',
    strategy_mode: 'joint',
    question: '检验量价关系',
    experiments: [],
    timeline: { round: 1, current, stages: stages.reverse() },
    progress: {
      events: [
        { stage: 'direct_exp_gen', round: 1, kind: 'tasks', value: [{ name: 'test_factor', formula: 'x=1' }] },
      ],
    },
    research_rounds: [
      {
        round: 1,
        trading_team: {
          expected_roles: ['index'],
          reports: { index: '结论：参考 [E-abc]。' },
          role_deliveries: {
            index: {
              status: 'complete',
              sections: [{ kind: 'observation', text: '观察：参考 [E-abc]。', evidence_ids: ['E-abc'] }],
              facts: [],
            },
          },
        },
        trading_queries: [
          {
            role: 'index',
            evidence_id: 'E-abc',
            request: { tool: 'market_query', arguments: {} },
            result: { status: 'success', rows: [{ date: '2026-01-02', close: 3 }] },
          },
        ],
        rd_search: { stop: '已完成' },
        rd_queries: [],
        proposal: { idea: '量价关系' },
      },
    ],
  }
}

test('shared receipt, field citation, RD drilldown and return to role', async (t) => {
  const run = data()
  const r = run.research_rounds[0]
  r.trading_queries[0].role = 'market'
  r.trading_team.receipt_uses = { 'E-abc': [{ role: 'index', trigger: 'model' }] }
  r.rd_queries = [
    {
      purpose: '按日期核对',
      request: { tool: 'read_evidence', arguments: { evidence_id: 'E-abc' } },
      result: { row_page: [{ date: '2026-01-02' }] },
    },
    { request: { tool: 'market_query' }, result: { status: 'failed', error: '来源超时' } },
  ]
  r.rd_search.relied_on = ['E-abc:close']
  const { d } = await fixture(t, run)
  const click = async (selector, pattern) => {
    ;[...d.querySelectorAll(selector)].find((el) => pattern.test(el.textContent)).click()
    await tick()
  }
  d.querySelector('.wf-track button').click()
  await tick()
  assert.match(d.querySelector('.team article').textContent, /共享读取 1/)
  await click('.team button', /本节依据/)
  assert.match(d.querySelector('.trace-detail').textContent, /RD 已引用/)
  await click('.trace-children button', /后续核查/)
  assert.match(d.querySelector('.trace-detail').textContent, /按日期核对/)
  await click('.stage-content button', /返回上一级/)
  await click('.stage-content button', /返回/)
  assert.ok(d.querySelector('.team'))
  d.querySelectorAll('.wf-track button')[1].click()
  await tick()
  await click('.trace-filter button', /失败与缺口/)
  assert.equal(d.querySelectorAll('.trace-list button').length, 1)
  assert.match(d.querySelector('.trace-list').textContent, /来源超时/)
})

test('factor diagnostics and model comparison stay in their own stage and round', async (t) => {
  const run = data()
  const series = [1, 2].map((value) => ({
    date: '2026-01-0' + value,
    value,
    prediction: value,
    actual: 0,
    error: value,
  }))
  const model = { n: 2, rmse_bp: 1, hit: 50, metrics: { gain_pp: 0.3 }, series }
  run.progress.labs = [
    {
      round: 1,
      workspace: 'one',
      strategies: {
        selected: 0,
        rows: [{ rule: { threshold_bp: 0, size_pct: 50, ramp_bp: 0 }, changed_days: 0 }],
      },
      winner: 'ridge',
      factors: [{ name: 'history', valid: 2, total: 2, unique: 2, groups: [{ n: 2, mean_pct: -1 }], series }],
      models: [
        { ...model, name: 'ridge' },
        { ...model, name: 'forest' },
      ],
    },
    { round: 2, workspace: 'two', factors: [{ name: 'hidden' }], models: [] },
  ]
  const { d } = await fixture(t, run)
  const lab = () => d.querySelector('.factor-lab')
  assert.match(lab().textContent, /history/)
  assert.doesNotMatch(lab().textContent, /hidden/)
  assert.equal(lab().querySelectorAll('.lab-bar').length, 1)
  d.querySelectorAll('.wf-track button')[4].click()
  await tick()
  assert.match(lab().textContent, /岭回归 · 入选/)
  assert.match(lab().textContent, /无法比较仓位规则/)
  lab().querySelectorAll('.trace-filter button')[1].click()
  await tick()
  assert.equal(lab().querySelector('[aria-pressed=true]').textContent, '随机森林')
  assert.equal(lab().querySelectorAll('figure').length, 3)
})

test('shows the selection folds, regime and formula check separately', async (t) => {
  const run = data()
  const trial = { name: 'ridge', params: { alpha: 0.1 }, chosen: true, errors: [1, 2, 3], rmse: 2 }
  const base = { names: [], scope: 'base', errors: [3, 3, 3], rmse: 3 }
  const selected = { ...base, names: ['price'], rmse: 2 }
  run.progress.checks = { 1: [{ name: 'price', passed: true, mismatches: 0, expression: 'ret(close,5)' }] }
  run.progress.labs = [
    {
      round: 1,
      workspace: 'study',
      factors: [],
      models: [{ name: 'blend', metrics: {}, series: [] }],
      winner: 'blend',
      study: {
        quality: [],
        base_count: 20,
        winner: 'blend',
        combinations: [base, selected],
        selected,
        unavailable_dates: [],
        trials: [trial],
        folds: [{ start: '2025-01-01', end: '2025-02-01' }],
        losses: { blend: 1 },
        regime: { threshold: 0.01, high: 'ridge', low: 'group' },
      },
    },
  ]
  const { d } = await fixture(t, run)
  assert.match(d.querySelector('.stage-content').textContent, /复算一致/)
  d.querySelectorAll('.wf-track button')[4].click()
  await tick()
  const panel = d.querySelector('.study-view')
  assert.equal(panel.querySelectorAll('.lab-bar').length, 2)
  for (const [i, pattern] of [
    [1, /alpha = 0.1/],
    [2, /STD5/],
    [3, /2025-01-01/],
  ]) {
    panel.querySelectorAll('nav button')[i].click()
    await tick()
    assert.match(panel.textContent, pattern)
  }
})
test('manager recovery shows the specific action without starting it', async (t) => {
  const { d, posted } = await fixture(t, {
    ...data('team'),
    status: 'failed',
    can_stop: false,
    can_recheck_manager: true,
  })
  assert.equal(d.querySelector('.continue button').textContent, '从经理复核继续')
  assert.equal(d.querySelector('.continue input'), null)
  assert.deepEqual(posted, [])
})
test('finished investigation can restart design without rechecking the manager', async (t) => {
  const { d, posted } = await fixture(t, {
    ...data('progress'),
    status: 'cancelled',
    can_stop: false,
    can_resume_design: true,
  })
  assert.equal(d.querySelector('.continue button').textContent, '从假设生成继续')
  assert.equal(d.querySelector('.continue input'), null)
  assert.deepEqual(posted, [])
})
test('bare proposal formula renders inside report prose', async (t) => {
  const run = data()
  run.progress.events.push({
    stage: 'direct_exp_gen',
    round: 1,
    kind: 'proposal',
    value: { text: '假设：研究量能。\n公式：G_t × ln( V_{t-1} / mean(V_{t-2}…V_{t-21}) )，再 z60。' },
  })
  const { d } = await fixture(t, run)
  d.querySelectorAll('.wf-track button')[2].click()
  await tick()
  assert.ok(d.querySelector('.hypothesis p math msub'))
})

test('seven stages, manual selection, citations, follow and settings', async (t) => {
  const { d, update } = await fixture(t, data())
  const view = () => d.querySelector('.stage-content').dataset.view
  const buttons = () => [...d.querySelectorAll('.wf-track button')]
  assert.equal(view(), 'coding')
  assert.equal(buttons().length, 7)
  assert.match(d.querySelector('.wf-task-list').textContent, /test_factor/)
  for (const [i, id] of ids.entries()) {
    buttons()[i].click()
    await tick()
    assert.equal(view(), id)
    assert.equal(buttons()[i].getAttribute('aria-pressed'), 'true')
    if (i === 2) assert.ok(d.querySelector('.formula math'))
  }
  buttons()[0].click()
  await tick()
  await update(data('running'))
  assert.equal(view(), 'team')
  d.querySelector('.citation').click()
  await tick()
  assert.equal(view(), 'evidence')
  d.querySelector('.stage-content button').click()
  await tick()
  assert.equal(view(), 'team')
  d.querySelector('.wf-follow').click()
  await tick()
  assert.equal(view(), 'charts')
  await update(data('feedback'))
  assert.equal(view(), 'review')
  d.querySelector('.wf-top button').click()
  await tick()
  assert.equal(view(), 'settings')
})
test('interrupted run, recovery button and return to list do not trigger jobs', async (t) => {
  const run = process.env.WORKFLOW_TEST_RUN
    ? await (await fetch('http://127.0.0.1:8874/api/rd/runs/fin_quant/' + process.env.WORKFLOW_TEST_RUN)).json()
    : { ...data('running'), status: 'cancelled', can_stop: false }
  if (!process.env.WORKFLOW_TEST_RUN) run.timeline.resume_stage = '1_coding'
  const { d, posted } = await fixture(t, run)
  assert.match(d.querySelector('#lab-state').textContent, /已停止/)
  assert.equal(d.querySelector('.continue button').textContent, '从训练继续')
  assert.equal(d.querySelector('.stage-content').dataset.view, 'charts')
  assert.equal(d.querySelector('.wf-follow'), null)
  if (process.env.WORKFLOW_TEST_RUN) {
    d.querySelectorAll('.wf-track button')[0].click()
    await tick()
    const roles = d.querySelectorAll('.team > nav button')
    assert.equal(roles.length, run.research_rounds[0].trading_team.expected_roles.length)
    for (const role of roles) {
      role.click()
      await tick()
      assert.equal(role.getAttribute('aria-pressed'), 'true')
      assert.ok(d.querySelector('.team article'))
    }
    d.querySelectorAll('.wf-track button')[1].click()
    await tick()
    assert.equal(d.querySelectorAll('.trace-list button').length, run.research_rounds[0].rd_queries.length)
    d.querySelector('.trace-list button').click()
    await tick()
    assert.ok(d.querySelector('.trace-detail .packet'))
  }
  d.querySelector('#controls button').click()
  await tick()
  assert.ok(d.querySelector('.records'))
  assert.deepEqual(posted, [])
})
test('auction comparison needs at least two methods and submits the selected methods', async (t) => {
  const { d, w } = await fixture(t, data(), '')
  d.querySelector('.examples button:last-child').click()
  await new Promise((resolve) => setTimeout(resolve, 390))
  d.querySelector('.composer button[type=button]').click()
  await tick()
  const methods = d.querySelectorAll('.lab-choice input')
  assert.equal(methods.length, 7)
  methods[2].click()
  await tick()
  assert.equal(d.querySelector('dialog footer button').disabled, true)
  methods[5].click()
  await tick()
  const sizing = d.querySelector('dialog option[value="compare"]').parentElement
  sizing.value = 'rd'
  sizing.dispatchEvent(new w.Event('change', { bubbles: true }))
  await tick()
  d.querySelector('dialog footer button').click()
  await new Promise((resolve) => setTimeout(resolve, 390))
  assert.match(d.querySelector('.composer').textContent, /2 种训练器对照/)
  let sent
  const fetch = w.fetch
  w.fetch = async (url, options) => {
    if (url === '/api/research/jobs') sent = JSON.parse(options.body)
    return fetch(url, options)
  }
  d.querySelector('.composer button.primary').click()
  await tick()
  assert.deepEqual(sent.training, {
    direction: 'factor',
    trainer: 'ridge',
    compare: ['ridge', 'forest'],
    sizing: 'rd',
  })
})

test('home, settings, tools, history and deep link work through React', async (t) => {
  const { d, posted } = await fixture(t, data(), '')
  assert.equal(d.querySelectorAll('#root main').length, 1)
  d.querySelector('.examples button:last-child').click()
  await tick()
  d.querySelector('.composer button[type=button]').click()
  await tick()
  assert.match(d.querySelector('dialog').textContent, /因子并发数/)
  assert.ok(d.querySelector('dialog option[value="deepagents"]'))
  d.querySelector('dialog header button').click()
  await tick()
  const mode = d.querySelector('select[aria-label="任务类型"]')
  for (const value of ['data', 'analysis']) {
    mode.value = value
    mode.dispatchEvent(new d.defaultView.Event('change', { bubbles: true }))
    await tick()
    d.querySelector('.composer button[type=button]').click()
    await tick()
    const dialog = d.querySelector('dialog')
    if (value === 'data') assert.match(dialog.textContent, /日线/)
    else assert.ok(dialog.querySelector('option[value="evidence"]'))
    dialog.querySelector('header button').click()
    await tick()
  }
  d.querySelector('.rail footer button').click()
  await tick()
  assert.match(d.querySelector('dialog').textContent, /日线/)
  d.querySelector('dialog header button').click()
  await tick()
  d.querySelector('.record').click()
  for (let i = 0; i < 25 && !d.querySelector('.wf-track'); i++) await tick()
  assert.equal(d.querySelectorAll('.wf-track button').length, 7)
  assert.ok(!posted.includes('/api/research/jobs'))
})
test('review separates acceptance from the frozen outcome and links the round export', async (t) => {
  const run = data('feedback')
  run.review_period = 'valid'
  run.frozen_evaluation = { round: 1, developer_accepted: true }
  run.experiments = [
    {
      decision: true,
      metrics: 'test',
      feedback: { decision: true, reason: '验证改善', new_hypothesis: '核对成交' },
      account: { gain_pp: 1 },
      verification: '扣费后跑赢基线',
      holdout: { gain_pp: -0.5 },
      holdout_status: '扣费后落后基线',
      archive_url: '/reviews/1',
    },
  ]
  const { d } = await fixture(t, run)
  const review = d.querySelector('.rd-review')
  assert.match(review.textContent, /评审采纳/)
  assert.match(review.textContent, /后段|冻结后/)
  assert.match(review.textContent, /扣费后落后基线/)
  assert.match(review.textContent, /核对成交/)
  assert.equal(review.querySelector('a[download]').getAttribute('href'), '/reviews/1')
})
for (const [stage, label] of [
  ['2_running', '从评审继续'],
  ['3_feedback', '从归档继续'],
  ['4_record', '补完评估与导出'],
]) {
  test('late recovery ' + stage, async (t) => {
    const run = { ...data('feedback'), status: 'failed', can_stop: false }
    run.timeline.resume_stage = stage
    const { d, posted } = await fixture(t, run)
    assert.equal(d.querySelector('.continue button').textContent, label)
    assert.equal(d.querySelector('.continue input'), null)
    assert.deepEqual(posted, [])
  })
}
test('completed run keeps the comparison in training and the model decision in review', async (t) => {
  const run = data('record')
  Object.assign(run, { status: 'completed', can_stop: false })
  run.timeline.stages.forEach((s) => (s.state = 'completed'))
  run.progress.events.push({
    round: 1,
    stage: 'feedback',
    kind: 'review',
    value: { decision: false, reason: '证据不足' },
  })
  run.progress.ledgers = {
    sample: {
      kind: 'auction',
      phase: 'valid',
      initial: [100, 100, 100],
      days: [
        {
          date: '2026-01-05',
          equity: [97, 95, 96],
          orders: [0, 0, -100],
          cost: [2, 3, 2],
          changed: true,
          gap: 0.01,
          label: -0.01,
          score: 0.1,
        },
        {
          date: '2026-01-06',
          equity: [100, 101, 104],
          orders: [0, 0, 0],
          cost: [1, 2, 1],
          changed: false,
          gap: -0.02,
          label: 0.01,
          score: 0.1,
        },
      ],
    },
  }
  const { d } = await fixture(t, run)
  const buttons = d.querySelectorAll('.wf-track button')
  assert.equal(buttons[6].getAttribute('aria-pressed'), 'true')
  buttons[4].click()
  await tick()
  assert.match(d.querySelector('.perf-kpi').textContent, /1.000%/)
  buttons[5].click()
  await tick()
  assert.match(d.querySelector('.stage-content').textContent, /证据不足/)
  assert.equal(d.querySelector('.perf-orders'), null)
})

test('an old poll cannot override pause or update a different run', async (t) => {
  globalThis.window = globalThis
  const displayed = []
  let resolveOld,
    resolveLatest,
    number = 0
  const fake = async (url) => {
    if (url.endsWith('/pause')) return {}
    number++
    if (number === 1) return { status: 'running', can_pause: true, can_stop: true }
    if (number === 2)
      return new Promise((r) => {
        resolveOld = r
      })
    if (number === 3) return { status: 'paused', can_resume: true }
    return new Promise((r) => {
      resolveLatest = r
    })
  }
  const watcher = watchRun(
    { url: 'test', api: fake, display: (r) => displayed.push(r.status), refresh() {} },
    () => {},
  )
  await tick()
  const old = watcher.read()
  await watcher.act('pause')
  resolveOld({ status: 'running', can_stop: true })
  await old
  const last = watcher.read()
  watcher.close()
  delete globalThis.window
  resolveLatest({ status: 'completed' })
  await last
  assert.deepEqual(displayed, ['running', 'paused'])
})

test('render failure does not mark a failed request as successful and retry recovers', async (t) => {
  globalThis.window = globalThis
  let fail = true,
    state
  const watcher = watchRun(
    {
      url: 'test',
      api: async () => ({ status: 'completed' }),
      display() {
        if (fail) throw Error('render failed')
      },
    },
    (s) => {
      state = s
    },
  )
  await tick()
  assert.match(state.error, /render failed/)
  fail = false
  await watcher.read()
  assert.equal(state.error, undefined)
  assert.equal(state.run.status, 'completed')
  watcher.close()
  delete globalThis.window
})
