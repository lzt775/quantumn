import { useEffect, useState } from 'react'
export type Data = Record<string, any>
export type Route = {
  run?: string
  report?: string
  ticker?: string
  task?: string
  id?: string
  comparison?: string
  page?: string
}
export type Go = (route: Route) => void
export const active = (s: string) => ['queued', 'running', 'stopping', 'pausing'].includes(s)
export const message = (e: unknown) => (e instanceof Error ? e.message : String(e))
export const engines: Record<string, string> = {
  tools: '数据查询',
  trading: 'ETF 研究',
  rd: '因子实验',
  deepagents: '深度调研',
  comparison: '因子对比',
}
export const labels: Record<string, string> = {
  running: '运行中',
  completed: '已完成',
  queued: '排队中',
  cancelled: '已停止',
  stopping: '停止中',
  paused: '已暂停',
  pausing: '暂停中',
  failed: '运行失败',
  unavailable: '渠道异常',
  interrupted: '已中断',
  inactive: '进程已退出',
  incomplete: '未完成',
  unfinished: '无结果',
  no_valid_candidate: '未通过',
  abstained: '已弃权',
  pass: '校验通过',
  mismatch: '存在差异',
  registered: '已登记',
  review_failed: '复核失败',
  success: '已取得',
  partial: '部分覆盖',
  outside_coverage: '超出覆盖',
  no_match: '未匹配',
  invalid_parameters: '参数无效',
  permission_denied: '无权限',
  rate_limited: '渠道限流',
}
export const roleGroups = {
  分析师: {
    etf_analyst_v2: 'ETF 产品',
    market_analyst_v2: '行情',
    fundamentals_analyst_v2: '基本面',
    news_analyst_v2: '新闻',
    index: '指数与股票池',
    sector: '行业',
    financials: '财报',
    sentiment: '情绪',
  },
  研究与交易: { bull: '多方', bear: '空方', research_manager_v2: '研究经理', trader_v2: '交易员' },
  风险评议: {
    risky: '激进风险',
    safe_analyst_v2: '保守风险',
    neutral: '中性风险',
    risk_manager_v2: '风险经理',
  },
}
export const roleNames: Record<string, string> = Object.assign({}, ...Object.values(roleGroups))
export const toolNames: Record<string, string> = {
  auction_segments: '分段收益核验',
  auction_outcomes: '成交与收盘参考价',
  training_bars: '训练期行情',
  read_evidence: '读取证据原文',
  market_query: '公共数据',
  market_page: '回执翻页',
  market_original: '核对来源原文',
  lookup_news: '归档事件',
  lookup_filing: '持仓与财报',
  stock_disclosures: '证券公告',
  stock_news: '个股资讯',
  get_etf_fundamentals: 'ETF 产品资料',
  lookup_market: '市场资料',
  get_research_feed: '行情来源',
  get_technical_indicators: '技术指标',
  get_stock_news_headlines_unified: '新闻标题',
  get_index_data: '指数行情',
  get_sector_daily_tool: '行业行情',
  get_market_breadth: '市场宽度',
}

export const fmt = (n: number, d = 2) =>
  Number.isFinite(n) ? n.toLocaleString('zh-CN', { minimumFractionDigits: d, maximumFractionDigits: d }) : '—'
export function stamp(iso: string) {
  const n = Date.parse(iso)
  return Number.isFinite(n) ? new Date(n + 28800000).toISOString().slice(0, 16).replace('T', ' ') : '—'
}
export const time = (t: string) =>
  t ? new Date(t).toLocaleTimeString('zh-CN', { hour12: false, timeZone: 'Asia/Shanghai' }) : '—'
export const esc = encodeURIComponent
export function api<T = Data>(url: string, body?: unknown): Promise<T> {
  return fetch(
    url,
    body === undefined
      ? { cache: 'no-store' }
      : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) },
  ).then(async (r) => {
    if (!r.ok) {
      const { detail } = await r.json().catch(() => ({}))
      throw Error(
        Array.isArray(detail) ? detail.map((x) => x.msg).join('，') : detail || '读取失败 · ' + r.status,
      )
    }
    return r.json()
  })
}
export function useResource<T>(key: string, get: () => Promise<T>, poll?: (value: T) => boolean) {
  const [result, set] = useState<{ key: string; data?: T; error?: string }>({ key: '' })
  const [nonce, reload] = useState(0)
  useEffect(() => {
    let alive = true,
      timer: number
    async function read() {
      try {
        const data = await get()
        if (!alive) return
        set({ key, data })
        if (poll?.(data)) timer = window.setTimeout(read, 3000)
      } catch (e) {
        if (alive) {
          set((old) => ({ ...(old.key === key ? old : { key }), error: message(e) }))
          if (poll) timer = window.setTimeout(read, 5000)
        }
      }
    }
    void read()
    return () => {
      alive = false
      window.clearTimeout(timer)
    }
  }, [key, nonce])
  return { ...(result.key === key ? result : {}), refresh: () => reload((n) => n + 1) }
}
