import { createRouter, createWebHistory } from 'vue-router'
import { isLoggedIn } from '@/api'

// 一级导航按用户问题收敛为：今天做什么、长期怎么投、资金如何安排、过去走了多远。
// 旧页面保留真实路由但不进入侧边栏，保证书签和详情入口兼容。
const routes = [
  {
    path: '/login', name: 'login',
    component: () => import('@/views/Login.vue'),
    meta: { public: true, layout: 'blank' },
  },
  { path: '/', redirect: '/today' },
  {
    path: '/today', name: 'today',
    component: () => import('@/views/Dashboard.vue'),
    meta: { title: '今日陪伴', icon: 'Odometer' },
  },
  {
    path: '/plan', name: 'plan',
    component: () => import('@/views/InvestmentPlanHub.vue'),
    meta: { title: '我的投资计划', icon: 'Calendar' },
  },
  {
    path: '/funding', name: 'funding',
    component: () => import('@/views/Funding.vue'),
    meta: { title: '我的资金能力', icon: 'Wallet' },
  },
  {
    path: '/growth', name: 'growth',
    component: () => import('@/views/WealthArchive.vue'),
    meta: { title: '我的投资成长', icon: 'Sunrise' },
  },
  { path: '/dashboard', redirect: '/today' },
  {
    path: '/positions', name: 'positions',
    component: () => import('@/views/Positions.vue'),
    meta: { parent: '/plan' },
  },
  {
    path: '/allocation', name: 'allocation',
    component: () => import('@/views/Allocation.vue'),
    meta: { parent: '/plan' },
  },
  {
    path: '/watchlist', name: 'watchlist',
    component: () => import('@/views/Watchlist.vue'),
    meta: { parent: '/plan' },
  },
  {
    path: '/plans', name: 'plans',
    component: () => import('@/views/Plans.vue'),
    meta: { parent: '/plan' },
  },
  {
    path: '/strategy', name: 'strategy',
    component: () => import('@/views/Strategy.vue'),
    meta: { parent: '/plan' },
  },
  {
    path: '/market', name: 'market',
    component: () => import('@/views/Market.vue'),
    meta: { parent: '/today' },
  },
  { path: '/wealth', redirect: '/growth' },
]

const router = createRouter({ history: createWebHistory(), routes })
router.beforeEach((to) => {
  if (to.meta.public) return isLoggedIn() ? '/today' : true
  if (!isLoggedIn()) return { path: '/login', query: { redirect: to.fullPath } }
  return true
})

export default router
export { routes }
