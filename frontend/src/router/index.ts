import { createRouter, createWebHistory } from 'vue-router'

// 页面顺序即侧边栏顺序：先看结果（仪表盘/持仓/配置），再管规则（关注/计划/参数），
// 最后是回顾与长期档案（市场监控/财富积累）。
const routes = [
  { path: '/', redirect: '/dashboard' },
  {
    path: '/dashboard', name: 'dashboard',
    component: () => import('@/views/Dashboard.vue'),
    meta: { title: '仪表盘', icon: 'Odometer' },
  },
  {
    path: '/positions', name: 'positions',
    component: () => import('@/views/Positions.vue'),
    meta: { title: '持仓管理', icon: 'Wallet' },
  },
  {
    path: '/allocation', name: 'allocation',
    component: () => import('@/views/Allocation.vue'),
    meta: { title: '资产配置', icon: 'PieChart' },
  },
  {
    path: '/watchlist', name: 'watchlist',
    component: () => import('@/views/Watchlist.vue'),
    meta: { title: '关注列表', icon: 'Star' },
  },
  {
    path: '/plans', name: 'plans',
    component: () => import('@/views/Plans.vue'),
    meta: { title: '定投计划', icon: 'Calendar' },
  },
  {
    path: '/strategy', name: 'strategy',
    component: () => import('@/views/Strategy.vue'),
    meta: { title: '策略参数', icon: 'Setting' },
  },
  {
    path: '/market', name: 'market',
    component: () => import('@/views/Market.vue'),
    meta: { title: '市场监控', icon: 'TrendCharts' },
  },
  {
    path: '/wealth', name: 'wealth',
    component: () => import('@/views/WealthArchive.vue'),
    meta: { title: '财富积累', icon: 'Sunrise' },
  },
]

export default createRouter({ history: createWebHistory(), routes })
export { routes }
