import { createRouter, createWebHistory } from 'vue-router'

import AdminAuthPage from './components/AdminAuthPage.vue'
import { api } from './api'
import { clearAuthSession, useAdminAuth } from './auth'

// Keep one async wrapper per page so KeepAlive can reuse the same instance
// across the page's sub-routes (console, instances, and settings).
const WorkerConsole = () => import('./components/WorkerConsole.vue')
const AccountPanel = () => import('./components/AccountPanel.vue')
const AuditPanel = () => import('./components/AuditPanel.vue')
const RevenueCenter = () => import('./components/RevenueCenter.vue')
const AdminManagement = () => import('./components/AdminManagement.vue')

const routes = [
  { path: '/login', name: 'login', component: AdminAuthPage, meta: { guest: true } },
  { path: '/register', name: 'register', component: AdminAuthPage, meta: { guest: true } },
  { path: '/forgot-password', name: 'forgot-password', component: AdminAuthPage, meta: { guest: true } },
  { path: '/', name: 'console', component: WorkerConsole, meta: { requiresAuth: true, navigationParts: ['core', 'instances'] } },
  { path: '/instances', name: 'console-instances', component: WorkerConsole, meta: { requiresAuth: true, navigationParts: ['core', 'instances'] } },
  { path: '/settings', name: 'console-settings', component: WorkerConsole, meta: { requiresAuth: true, navigationParts: ['core', 'settings'] } },
  { path: '/accounts', name: 'accounts', component: AccountPanel, meta: { requiresAuth: true, navigationParts: ['core', 'accountDetails', 'instances', 'audit'] } },
  { path: '/audit', name: 'audit', component: AuditPanel, meta: { requiresAuth: true, navigationParts: ['audit'] } },
  { path: '/revenue', name: 'revenue', component: RevenueCenter, meta: { requiresAuth: true, navigationParts: ['revenue'] } },
  { path: '/management', name: 'management', component: AdminManagement, meta: { requiresAuth: true, navigationParts: ['management'] } },
  { path: '/users', redirect: '/management' },
]

const historyBase = window.location.pathname.startsWith('/ticket-fufu')
  ? '/ticket-fufu/'
  : '/'

const router = createRouter({
  history: createWebHistory(historyBase),
  routes,
})

router.beforeEach(async to => {
  const auth = useAdminAuth()
  if (!auth.state.ready) {
    try {
      await api.authRefresh()
    } catch {
      clearAuthSession()
    }
  }
  if (to.meta.requiresAuth && !auth.state.user) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  if (to.meta.superAdmin && auth.state.user?.role !== 'super_admin') {
    return { name: 'console' }
  }
  if (to.meta.guest && auth.state.user) {
    return { name: 'console' }
  }
  return true
})

export default router
