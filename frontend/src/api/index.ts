import axios from 'axios'
import { ElMessage } from 'element-plus'

const TOKEN_KEY = 'etf_access_token'
const REFRESH_KEY = 'etf_refresh_token'
const USER_KEY = 'etf_current_user'

export const getToken = () => localStorage.getItem(TOKEN_KEY) ?? ''
export const setToken = (t: string) => localStorage.setItem(TOKEN_KEY, t)
export const getRefreshToken = () => localStorage.getItem(REFRESH_KEY) ?? ''
export const getStoredUser = () => {
  try { return JSON.parse(localStorage.getItem(USER_KEY) || 'null') }
  catch { return null }
}
export const isLoggedIn = () => Boolean(getToken() && getRefreshToken())
export const clearAuth = () => {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(REFRESH_KEY)
  localStorage.removeItem(USER_KEY)
}
const saveAuth = (data: any) => {
  localStorage.setItem(TOKEN_KEY, data.access_token)
  localStorage.setItem(REFRESH_KEY, data.refresh_token)
  localStorage.setItem(USER_KEY, JSON.stringify(data.user))
}

const http = axios.create({ baseURL: '/api/v1', timeout: 120_000 })

http.interceptors.request.use((cfg) => {
  const t = getToken()
  if (t) cfg.headers.Authorization = `Bearer ${t}`
  return cfg
})

let refreshing: Promise<any> | null = null
http.interceptors.response.use(
  (r) => r,
  async (err) => {
    const status = err.response?.status
    const original = err.config as any
    const isAuthRequest = String(original?.url || '').startsWith('/auth/')
    if (status === 401 && !isAuthRequest && !original?._retried && getRefreshToken()) {
      original._retried = true
      try {
        refreshing ??= http.post('/auth/refresh', { refresh_token: getRefreshToken() })
        const response = await refreshing
        saveAuth(response.data)
        original.headers.Authorization = `Bearer ${response.data.access_token}`
        return http(original)
      } catch (refreshError) {
        clearAuth()
        if (window.location.pathname !== '/login') window.location.assign('/login')
        return Promise.reject(refreshError)
      } finally {
        refreshing = null
      }
    }
    if (status === 401 && !isAuthRequest) {
      clearAuth()
      if (window.location.pathname !== '/login') window.location.assign('/login')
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
  login: async (username: string, password: string) => {
    const data = await post<any>('/auth/login', { username, password })
    saveAuth(data)
    return data
  },
  requestEmailCode: (email: string, purpose: 'login' | 'register') =>
    post<any>('/auth/email/code', { email, purpose }),
  emailAuth: async (email: string, code: string, registering = false, displayName = '') => {
    const data = await post<any>(registering ? '/auth/email/register' : '/auth/email/login', {
      email, code, display_name: displayName || undefined,
      privacy_policy_version: registering ? '2026-08-10' : undefined,
    })
    saveAuth(data)
    return data
  },
  me: () => get<any>('/auth/me'),
  logout: async () => {
    const refreshToken = getRefreshToken()
    try {
      if (refreshToken) await post<any>('/auth/logout', { refresh_token: refreshToken })
    } finally {
      clearAuth()
    }
  },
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

  allocation: () => get<any>('/portfolio/analysis'),
  portfolio: () => get<any>('/portfolio'),
  replacePortfolioAllocations: (allocations: object[]) =>
    put<any>('/portfolio/allocations', { allocations }),

  watchlist: () => get<any[]>('/user-watchlist'),
  addWatchlist: (instrumentId: number) => post<any>(`/user-watchlist/${instrumentId}`),
  initializeWatchlist: (instrumentId: number, days = 365) =>
    post<any>(`/user-watchlist/${instrumentId}/sync`, undefined, { days }),
  removeWatchlist: (instrumentId: number) =>
    http.delete(`/user-watchlist/${instrumentId}`).then((r) => r.data),
  etf: (code: string) => get<any>(`/etfs/${code}`),

  plans: () => get<any>('/plans'),
  setPlan: (body: object) => post<any>('/plans', body),
  setPlanStatusById: (planId: number, status: 'active' | 'paused' | 'ended') =>
    http.patch(`/plans/id/${planId}/status`, { status }).then((r) => r.data),
  endPlanById: (planId: number) =>
    http.delete(`/plans/id/${planId}`).then((r) => r.data),
  planExecutions: (params?: object) => get<any[]>('/plan-executions', params),

  strategyConfig: () => get<Record<string, Record<string, number>>>('/strategy-config'),
  setStrategyParam: (body: object) => put<any>('/strategy-config', body),
  cashPlan: () => get<any>('/cash-plan'),
  setCashPlan: (body: object) => put<any>('/cash-plan', body),
  investmentBudget: (period?: string) =>
    get<any>('/investment-budget', period ? { period } : undefined),
  investmentBudgets: (limit = 24) => get<any[]>('/investment-budgets', { limit }),
  setInvestmentBudget: (body: object) => put<any>('/investment-budget', body),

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
