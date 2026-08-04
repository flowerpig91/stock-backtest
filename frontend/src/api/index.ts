import axios from 'axios'
import { ElMessage, ElMessageBox } from 'element-plus'

const TOKEN_KEY = 'etf_access_token'

export const getToken = () => localStorage.getItem(TOKEN_KEY) ?? ''
export const setToken = (t: string) => localStorage.setItem(TOKEN_KEY, t)

const http = axios.create({ baseURL: '/api', timeout: 120_000 })

http.interceptors.request.use((cfg) => {
  const t = getToken()
  if (t) cfg.headers['X-Access-Token'] = t
  return cfg
})

// 401 时弹一次输入框让用户补 token，而不是把人扔到一个空白页面上自己猜原因。
// 本机自用（后端绑 127.0.0.1 且未设 token）时后端直接放行，这段不会触发。
let promptOpen = false
http.interceptors.response.use(
  (r) => r,
  async (err) => {
    const status = err.response?.status
    if (status === 401 && !promptOpen) {
      promptOpen = true
      try {
        const { value } = await ElMessageBox.prompt(
          '此服务需要访问密码（在 monitor/config.py 中配置，也可由 ETF_ACCESS_TOKEN 环境变量覆盖）。',
          '需要访问令牌',
          { inputType: 'password', confirmButtonText: '保存', cancelButtonText: '取消' },
        )
        if (value) {
          setToken(value)
          ElMessage.success('已保存，正在重试')
          return http(err.config)
        }
      } catch {
        /* 用户取消 */
      } finally {
        promptOpen = false
      }
    } else if (status !== 401) {
      ElMessage.error(err.response?.data?.detail ?? err.message ?? '请求失败')
    }
    return Promise.reject(err)
  },
)

const get = <T>(url: string, params?: object) => http.get<T>(url, { params }).then((r) => r.data)
const post = <T>(url: string, body?: object, params?: object) =>
  http.post<T>(url, body, { params }).then((r) => r.data)
const put = <T>(url: string, body?: object) => http.put<T>(url, body).then((r) => r.data)

export const api = {
  dashboard: () => get<any>('/dashboard'),
  scan: (notify = false) => post<any>('/scan', undefined, { notify }),
  snapshots: (limit = 180) => get<any[]>('/snapshots', { limit }),

  positions: () => get<any>('/positions'),
  trades: (code?: string) => get<any[]>('/trades', code ? { code } : undefined),
  createTrade: (body: object) => post<any>('/trades', body),
  linkTradePlan: (tradeId: number, body: object) =>
    http.patch(`/trades/${tradeId}/plan-execution`, body).then((r) => r.data),
  syncPosition: (code: string, body: object) => post<any>(`/positions/${code}/sync`, body),
  cash: () => get<any>('/cash'),
  changeCash: (body: object) => post<any>('/cash', body),

  allocation: () => get<any>('/asset-allocation'),
  setAllocation: (body: object) => put<any>('/asset-allocation', body),
  setCashAllocation: (body: object) => put<any>('/asset-allocation/cash', body),

  watchlist: () => get<any[]>('/watchlist'),
  addWatchlist: (body: object) => post<any>('/watchlist', body),
  initializeWatchlist: (code: string, days = 365) =>
    post<any>(`/watchlist/${code}/initialize`, undefined, { days }),
  removeWatchlist: (code: string) => http.delete(`/watchlist/${code}`).then((r) => r.data),
  etfInfo: () => get<any[]>('/etf-info'),

  plans: () => get<any>('/plans'),
  setPlan: (body: object) => put<any>('/plans', body),
  planExecutions: (params?: object) => get<any[]>('/plan-executions', params),
  checkins: (params?: object) => get<any[]>('/dca-checkin', params),
  addCheckin: (body: object) => post<any>('/dca-checkin', body),

  strategyConfig: () => get<Record<string, Record<string, number>>>('/strategy-config'),
  setStrategyParam: (body: object) => put<any>('/strategy-config', body),
  cashPlan: () => get<any>('/cash-plan'),
  setCashPlan: (body: object) => put<any>('/cash-plan', body),
  investmentBudget: (period?: string) =>
    get<any>('/investment-budget', period ? { period } : undefined),
  investmentBudgets: (limit = 24) => get<any[]>('/investment-budgets', { limit }),
  setInvestmentBudget: (body: object) => put<any>('/investment-budget', body),
  systemConfig: () => get<Record<string, string>>('/system-config'),
  setSystemConfig: (body: object) => put<any>('/system-config', body),

  signals: (limit = 100) => get<any[]>('/signals', { limit }),
  ackSignal: (id: number, handled: boolean) =>
    http.patch(`/signals/${id}/ack`, { handled }).then((r) => r.data),
  dailyReport: (days = 30, code?: string) =>
    get<any[]>('/daily-report', code ? { days, code } : { days }),
  rangeMetrics: (code: string, range_type?: string) =>
    get<any[]>('/range-metrics', range_type ? { code, range_type } : { code }),
  premiumHistory: (code: string, days = 365) => get<any>('/premium-history', { code, days }),
  backfillPremium: (code: string, days = 183) =>
    post<any>('/premium-history/backfill', undefined, { code, days }),
  marketState: (date?: string) => get<any>('/market-state', date ? { date } : undefined),

  discipline: (period = 'ytd') => get<any>('/discipline', { period }),
  monthlyReview: (year?: number, month?: number) =>
    get<any>('/monthly-review', year && month ? { year, month } : undefined),
  wealthArchive: (historyMonths = 12, asOf?: string) =>
    get<any>('/wealth-archive', {
      history_months: historyMonths,
      ...(asOf ? { as_of: asOf } : {}),
    }),
  wealthPlanning: (years = 10) => get<any>('/wealth-planning', { years }),
}

export default http
