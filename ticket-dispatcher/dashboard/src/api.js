/**
 * API 客户端：通过 Vite proxy 转发到 FastAPI 后端。
 * 开发模式：/api/* -> http://localhost:8000/*
 */
import { accessToken, adminPerspective, clearAuthSession, setAuthSession } from './auth'
import { MANAGEMENT_PERSPECTIVE } from './managementPerspective.js'
import {
  scheduleWebSocketReconnect,
  shouldRefreshUnauthorizedRequest,
} from './websocketPolicy.js'

const ADMIN_PREFIX = '/ticket-fufu'
const API_BASE = import.meta.env.VITE_API_BASE
  ?? (location.port === '3000' ? '/api' : (location.pathname.startsWith(ADMIN_PREFIX) ? `${ADMIN_PREFIX}/api` : ''))

export const adminGeetest4ScriptUrl = `${API_BASE}/auth/geetest/bootstrap.js`

function absoluteApiBase() {
  const base = new URL(API_BASE || '/', location.origin)
  return base.href.replace(/\/$/, '')
}

function browserHelperUri(ticket) {
  const query = new URLSearchParams({
    ticket: String(ticket || ''),
    api: absoluteApiBase(),
  })
  return `ticket-bili://open?${query.toString()}`
}

function headers() {
  const result = { 'Content-Type': 'application/json' }
  const token = accessToken()
  if (token) {
    result.Authorization = `Bearer ${token}`
    if (adminPerspective() === MANAGEMENT_PERSPECTIVE.LEVEL_ONE) {
      result['X-Admin-Perspective'] = MANAGEMENT_PERSPECTIVE.LEVEL_ONE
    }
  }
  return result
}

async function responseError(res, preferServerDetail = false) {
  let detail = ''
  try {
    const data = await res.json()
    detail = data.detail || data.message || ''
  } catch { /* ignore */ }
  let message = '请求未成功，请稍后重试'
  if (res.status === 401) message = detail || '登录状态已失效，请重新登录'
  else if (res.status === 429) message = '操作频繁，请稍后重试'
  else if (res.status >= 500) message = preferServerDetail && detail
    ? detail
    : '服务繁忙，请稍后重试'
  else if (detail) message = detail
  const error = new Error(message)
  error.status = res.status
  return error
}

async function safeFetch(url, options = {}) {
  try {
    return await fetch(url, options)
  } catch {
    throw new Error('网络连接不稳定，请稍后重试')
  }
}

function cookie(name) {
  const prefix = `${encodeURIComponent(name)}=`
  const entry = document.cookie.split('; ').find(item => item.startsWith(prefix))
  return entry ? decodeURIComponent(entry.slice(prefix.length)) : ''
}

function adminCsrfCookie() {
  return cookie('__Host-td_admin_csrf') || cookie('td_admin_csrf')
}

let refreshPromise = null

export async function refreshAdminSession() {
  if (refreshPromise) return refreshPromise
  refreshPromise = (async () => {
    const csrf = adminCsrfCookie()
    if (!csrf) {
      clearAuthSession()
      const error = new Error('没有可恢复的登录状态')
      error.status = 401
      error.code = 'AUTH_REQUIRED'
      throw error
    }
    const res = await safeFetch(`${API_BASE}/auth/refresh`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRF-Token': csrf,
      },
      body: '{}',
    })
    if (!res.ok) {
      clearAuthSession()
      throw await responseError(res)
    }
    const payload = await res.json()
    setAuthSession(payload)
    return payload
  })().finally(() => {
    refreshPromise = null
  })
  return refreshPromise
}

async function request(path, options = {}, retry = true, preferServerDetail = false, responseType = 'json') {
  const requestPerspective = adminPerspective()
  const res = await safeFetch(`${API_BASE}${path}`, {
    credentials: 'same-origin',
    ...options,
    headers: { ...headers(), ...(options.headers || {}) },
  })
  if (requestPerspective !== adminPerspective()) {
    const error = new Error('身份视角已切换，本次旧请求已忽略')
    error.code = 'ADMIN_PERSPECTIVE_CHANGED'
    throw error
  }
  const canRefresh = shouldRefreshUnauthorizedRequest(path, res.status, retry)
  if (canRefresh) {
    await refreshAdminSession()
    return request(path, options, false, preferServerDetail, responseType)
  }
  if (!res.ok) throw await responseError(res, preferServerDetail)
  return responseType === 'blob' ? res.blob() : res.json()
}

const get = path => request(path)
const post = (path, body) => request(path, {
  method: 'POST',
  body: JSON.stringify(body),
})
const postWithServerDetail = (path, body) => request(path, {
  method: 'POST',
  body: JSON.stringify(body),
}, true, true)
const patch = (path, body) => request(path, {
  method: 'PATCH',
  body: JSON.stringify(body),
})
const put = (path, body) => request(path, {
  method: 'PUT',
  body: JSON.stringify(body),
})
const del = path => request(path, { method: 'DELETE' })
const getBlob = path => request(path, {}, true, false, 'blob')

export const api = {
  authGeetestConfig: scene => get(`/auth/geetest/config?scene=${encodeURIComponent(scene)}`),
  authRegistrationCode: data => post('/auth/register/email-code', data),
  authRegister: data => post('/auth/register', data),
  authPasswordResetCode: data => post('/auth/password-reset/email-code', data),
  authPasswordReset: data => post('/auth/password-reset', data),
  authLogin: async data => {
    const payload = await post('/auth/login', data)
    setAuthSession(payload)
    return payload
  },
  authRefresh: refreshAdminSession,
  authLogout: async () => {
    const csrf = adminCsrfCookie()
    try {
      await request('/auth/logout', {
        method: 'POST',
        headers: csrf ? { 'X-CSRF-Token': csrf } : {},
        body: '{}',
      }, false)
    } finally {
      clearAuthSession()
    }
  },
  authMe: () => get('/auth/me'),
  authWsTicket: () => post('/auth/ws-ticket', {}),
  authPresence: (clientId, active, { keepalive = false } = {}) => request('/auth/presence', {
    method: 'POST',
    keepalive,
    body: JSON.stringify({ client_id: clientId, active }),
  }, false),
  adminUsers: () => get('/auth/admin/users'),
  adminManagementUsers: () => get('/auth/admin/management-users'),
  adminInvitationCode: () => get('/auth/invitation-code'),
  adminUserUpdate: (id, data) => patch(`/auth/admin/users/${encodeURIComponent(id)}`, data),
  adminUserDelete: id => del(`/auth/admin/users/${encodeURIComponent(id)}`),
  adminAuthorizationCodeSet: (id, code) => put(`/auth/admin/users/${encodeURIComponent(id)}/authorization-code`, { code }),
  adminAuthorizationCodeToggle: (id, enabled) => patch(`/auth/admin/users/${encodeURIComponent(id)}/authorization-code`, { enabled }),
  adminAccountOwnerUpdate: (id, ownerAdminId) => patch(`/admin/accounts/${encodeURIComponent(id)}/owner`, { owner_admin_id: ownerAdminId }),
  adminAccountActivityUpdate: (id, projectId) => patch(`/admin/accounts/${encodeURIComponent(id)}/activity`, { project_id: projectId }),
  adminTicketCatalog: () => get('/admin/ticket-catalog'),
  adminTicketCatalogCreate: data => post('/admin/ticket-catalog', data),
  adminTicketCatalogRename: (projectId, displayName) => patch(`/admin/ticket-catalog/${encodeURIComponent(projectId)}`, { display_name: displayName }),
  adminTicketCatalogDelete: projectId => del(`/admin/ticket-catalog/${encodeURIComponent(projectId)}`),
  navigationBootstrap: parts => get(`/admin/navigation-bootstrap?parts=${encodeURIComponent(parts.join(','))}`),
  cppBootstrap: () => get('/cpp/admin/bootstrap'),
  cppAdminLoginPassword: data => postWithServerDetail('/cpp/admin/accounts/login/password', data),
  cppAdminLoginSmsSend: data => postWithServerDetail('/cpp/admin/accounts/login/sms/send', data),
  cppAdminLoginSmsVerify: data => postWithServerDetail('/cpp/admin/accounts/login/sms/verify', data),
  cppAccountRefresh: id => postWithServerDetail(`/cpp/admin/accounts/${encodeURIComponent(id)}/refresh`, {}),
  cppAccountDelete: id => del(`/cpp/admin/accounts/${encodeURIComponent(id)}`),
  cppTaskAction: (id, data) => post(`/cpp/admin/tasks/${encodeURIComponent(id)}/action`, data),
  cppTaskDelete: id => del(`/cpp/admin/tasks/${encodeURIComponent(id)}`),
  cppTaskLogs: id => get(`/cpp/admin/tasks/${encodeURIComponent(id)}/logs`),
  cppAccountLogs: id => get(`/cpp/admin/accounts/${encodeURIComponent(id)}/logs`),
  cppEventInfo: id => get(`/cpp/admin/events/${encodeURIComponent(id)}`),
  cppTicketCatalog: () => get('/cpp/admin/ticket-catalog'),
  cppTicketCatalogCreate: data => post('/cpp/admin/ticket-catalog', data),
  cppTicketCatalogRename: (eventId, displayName) => patch(`/cpp/admin/ticket-catalog/${encodeURIComponent(eventId)}`, { display_name: displayName }),
  cppTicketCatalogDelete: eventId => del(`/cpp/admin/ticket-catalog/${encodeURIComponent(eventId)}`),

  workers:      () => get('/workers'),
  worker:       (id) => get(`/workers/${id}`),
  workerCreate: (data) => post('/workers', data),
  workerDelete: (id) => del(`/workers/${id}`),
  workerAssign: (id, data) => post(`/workers/${id}/assign`, data),
  workerStop:   (id) => post(`/workers/${id}/stop`, {}),
  workerPause:  (id) => post(`/workers/${id}/pause`, {}),
  workerResume: (id) => post(`/workers/${id}/resume`, {}),
  workerWatchLogs: (id, ttl = 30) => post(`/workers/${id}/logs/watch?ttl=${ttl}`, {}),
  workerRecentLogs: (id, limit = 300) => get(`/workers/${encodeURIComponent(id)}/logs/recent?limit=${limit}`),
  bhygSettings: () => get('/admin/bhyg/settings'),
  bhygSettingsSave: (data) => post('/admin/bhyg/settings', data),
  pushSettings: () => get('/admin/push/settings'),
  pushSettingsSave: (data) => post('/admin/push/settings', data),
  pushSettingsTest: (data) => post('/admin/push/test', data),
  accounts:    () => get('/accounts'),
  accountCookie: (id) => get(`/accounts/${encodeURIComponent(id)}/cookie`),
  accountBrowserLaunch: async (id) => {
    const payload = await post(`/accounts/${encodeURIComponent(id)}/browser-launch`, {})
    return { ...payload, helper_uri: browserHelperUri(payload.ticket) }
  },
  browserHelperDownloadUrl: () => `${absoluteApiBase()}/browser-helper/download/windows`,
  accountDelete: (id) => del(`/accounts/${id}`),
  accountSave:  (data) => post('/accounts/save', data),
  status:      () => get('/status'),
  metrics:     () => get('/metrics'),
  historyResults:  (limit = 50) => get(`/history/results?limit=${limit}`),
  historyAuditAttempts: (limit = 2000) => get(`/history/audit-attempts?limit=${limit}`),
  historyAuditApplications: (limit = 2000) => get(`/history/audit-applications?limit=${limit}`),
  historyWorkers:  (workerId, limit = 50) => get(`/history/workers?worker_id=${workerId || ''}&limit=${limit}`),
  historyOperations: (limit = 50) => get(`/history/operations?limit=${limit}`),
  events:      (n = 100) => get(`/events?n=${n}`),

  // 闲鱼收益与扫码登录。登录态仅保存在服务端，前端不会读取 Cookie。
  xianyuSession: () => get('/xianyu/session'),
  xianyuSessions: () => get('/xianyu/sessions'),
  xianyuQrGenerate: () => postWithServerDetail('/xianyu/qr/generate', {}),
  xianyuQrPoll: sessionId => postWithServerDetail('/xianyu/qr/poll', { session_id: sessionId }),
  xianyuSessionDelete: () => del('/xianyu/session'),
  xianyuOrderPrices: (orderIds, force = false, cachedOnly = false) => post('/xianyu/orders/prices', {
    order_ids: orderIds,
    force,
    cached_only: cachedOnly,
  }),
  xianyuMissingApplications: data => post('/xianyu/orders/missing-applications', data),
  xianyuActualRevenueReport: (orderId, data) => post(
    `/xianyu/orders/${encodeURIComponent(orderId)}/actual-revenue`,
    data,
  ),
  xianyuActualRevenueEvidence: reportId => get(
    `/xianyu/orders/actual-revenue/${encodeURIComponent(reportId)}/evidence`,
  ),
  xianyuActualRevenueEvidenceBlob: reportId => getBlob(
    `/xianyu/orders/actual-revenue/${encodeURIComponent(reportId)}/evidence/content`,
  ),
  xianyuActualRevenueRemove: orderId => del(
    `/xianyu/orders/${encodeURIComponent(orderId)}/actual-revenue`,
  ),

  // Bilibili 平台辅助（通过 src/platform/bilibili.py 扩展注册）
  bilibiliQrGen:      () => post('/bilibili/qr/gen', {}),
  bilibiliQrPoll:     (key) => post('/bilibili/qr/poll', { qrcode_key: key }),
  bilibiliEventInfo:  (id, accountId = '', saleDate = '') => post('/bilibili/event/info', { project_id: Number(id), account_id: accountId, sale_date: saleDate }),
  bilibiliEventStock: (id) => post('/bilibili/event/stock', { project_id: Number(id) }),
  bilibiliCheckLogin: (uid) => post('/bilibili/check/login', { uid }),
  bilibiliCheckLoginWithCookie: async (sessData) => {
    const res = await safeFetch(`${API_BASE}/bilibili/check/login/cookie`, {
      method: 'POST',
      headers: headers(),
      body: JSON.stringify({ sess_data: sessData }),
    })
    if (!res.ok) throw await responseError(res)
    return res.json()
  },
  bilibiliBuyerList: (accountId, force = false) => post('/bilibili/buyer/list', { account_id: accountId, force }),
  accountRefresh: (accountId) => post('/bilibili/account/refresh', { account_id: accountId }),
  accountRefreshAll: (accountIds) => post('/bilibili/account/refresh-all', { account_ids: accountIds }),
  bilibiliOrderList: (accountId, pageSize = 20) => post('/bilibili/order/list', { account_id: accountId, page_size: pageSize }),
  bilibiliOrderStatuses: (orders, force = false) => post('/bilibili/order/statuses', { orders, force }),
  bilibiliOrderPayparam: (accountId, orderId) => post('/bilibili/order/payparam', { account_id: accountId, order_id: orderId }),
  bilibiliLotteryReceive: (data) => post('/bilibili/lottery/receive', data),
  bilibiliBwsInfo: (data) => post('/bilibili/bws/reserve/info', data),
  bilibiliBwsReserve: (data) => post('/bilibili/bws/reserve/do', data),
  bilibiliBwsBind: (data) => post('/bilibili/bws/ticket/bind', data),
  bilibiliPushTest: (data) => post('/bilibili/push/test', data),

  publicEventInfo: (id, saleDate = '', token = '', lookup = {}) => post('/public/bilibili/event/info', {
    project_id: Number(id),
    sale_date: saleDate,
    token,
    ...lookup,
  }),
  publicSmsCaptcha: () => post('/public/bilibili/sms/captcha', {}),
  publicSmsSend: (data) => post('/public/bilibili/sms/send', data),
  publicSmsLogin: (phone, code, captchaKey) => post('/public/bilibili/sms/login', { phone, code, captcha_key: captchaKey }),
  publicQrGen: () => post('/public/bilibili/qr/gen', {}),
  publicQrPoll: (key) => post('/public/bilibili/qr/poll', { qrcode_key: key }),
  publicBuyerList: (token) => post('/public/bilibili/buyer/list', { token }),
  publicLogout: (token) => post('/public/logout', { token }),
  publicSubmitTask: (data) => post('/public/tasks/submit', data),
  publicTasks: (token) => post('/public/tasks', { token }),
  publicQueryTasks: (phone) => post('/public/tasks/query', { phone }),
  publicUpdateTask: (data) => post('/public/tasks/update', data),
  adminPublicTasks: (limit = 1000) => get(`/admin/public-tasks?limit=${limit}`),
  adminCreatePublicTask: (data) => post('/admin/public-tasks/manual', data),
  adminSetPublicTaskProgram: (taskId, program) => post(`/admin/public-tasks/${encodeURIComponent(taskId)}/program`, { program }),
  adminApprovePublicTask: (taskId, program = '') => post(`/admin/public-tasks/${encodeURIComponent(taskId)}/approve`, program ? { program } : {}),
  adminDispatchPublicTask: (taskId) => post(`/admin/public-tasks/${encodeURIComponent(taskId)}/dispatch`, {}),
  adminRejectPublicTask: (taskId, reason = '') => post(`/admin/public-tasks/${encodeURIComponent(taskId)}/reject`, { reason }),
  adminReleasePublicTaskCloud: (taskId) => post(`/admin/public-tasks/${encodeURIComponent(taskId)}/release-cloud`, {}),
  adminReleaseAllPublicTaskClouds: (taskIds = []) => post('/admin/public-tasks/release-all-clouds', { task_ids: taskIds }),
  adminStopPublicTask: (taskId) => post(`/admin/public-tasks/${encodeURIComponent(taskId)}/stop`, {}),
  adminPausePublicTask: (taskId) => post(`/admin/public-tasks/${encodeURIComponent(taskId)}/pause`, {}),
  adminResumePublicTask: (taskId) => post(`/admin/public-tasks/${encodeURIComponent(taskId)}/resume`, {}),
  adminStopPublicTaskInstance: (taskId) => post(`/admin/public-tasks/${encodeURIComponent(taskId)}/stop-instance`, {}),
  adminStartPublicTaskInstance: (taskId) => post(`/admin/public-tasks/${encodeURIComponent(taskId)}/start-instance`, {}),
  adminDeletePublicTask: (taskId) => del(`/admin/public-tasks/${encodeURIComponent(taskId)}`),
}

export function connectWs(onEvent, onStateChange, options = {}) {
  const wsPath = API_BASE ? `${API_BASE}/ws` : '/ws'
  const wsUrl = `${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}${wsPath}`
  let ws = null
  let stopped = false
  let initialTicket = String(options.initialTicket || '')

  function shouldReconnect() {
    if (stopped) return false
    if (typeof options.shouldReconnect === 'function') return options.shouldReconnect()
    return true
  }

  async function open() {
    onStateChange?.(false, 'connecting')
    try {
      let ticket = initialTicket
      initialTicket = ''
      if (!ticket) ({ ticket } = await api.authWsTicket())
      if (stopped) return
      ws = new WebSocket(`${wsUrl}?ticket=${encodeURIComponent(ticket)}`)
    } catch (error) {
      const retry = scheduleWebSocketReconnect(error, shouldReconnect(), open)
      onStateChange?.(false, retry ? 'connecting' : 'disconnected')
      return
    }
    ws.onopen = () => onStateChange?.(true, 'connected')
    ws.onmessage = (e) => {
      try { onEvent(JSON.parse(e.data)) } catch (err) { console.warn('[ws] 丢弃无法解析的事件消息', err) }
    }
    ws.onerror = () => {}   // onclose 会触发，这里只抑制未捕获错误日志
    ws.onclose = () => {
      const retry = scheduleWebSocketReconnect(null, shouldReconnect(), open)
      onStateChange?.(false, retry ? 'connecting' : 'disconnected')
    }
  }

  open()
  return {
    close() {
      stopped = true
      if (ws) ws.close()
    },
  }
}

// CPP 使用独立的云 Worker 日志通道。这里传递的是服务端转发的 cppticket 原始
// stdout，不根据开票时间在浏览器内推算倒计时，也不会订阅 B 站任务日志。
export function connectCppLogWs(onEvent, onStateChange) {
  const wsPath = API_BASE ? `${API_BASE}/cpp/admin/logs/ws` : '/cpp/admin/logs/ws'
  const wsUrl = `${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}${wsPath}`
  let ws = null
  let stopped = false

  async function open() {
    onStateChange?.(false, 'connecting')
    try {
      const { ticket } = await api.authWsTicket()
      if (stopped) return
      ws = new WebSocket(`${wsUrl}?ticket=${encodeURIComponent(ticket)}`)
    } catch (error) {
      const retry = scheduleWebSocketReconnect(error, !stopped, open)
      onStateChange?.(false, retry ? 'connecting' : 'disconnected')
      return
    }
    ws.onopen = () => onStateChange?.(true, 'connected')
    ws.onmessage = (event) => {
      try { onEvent(JSON.parse(event.data)) } catch (error) { console.warn('[cpp-log-ws] 丢弃无法解析的日志事件', error) }
    }
    ws.onerror = () => {}
    ws.onclose = () => {
      const retry = scheduleWebSocketReconnect(null, !stopped, open)
      onStateChange?.(false, retry ? 'connecting' : 'disconnected')
    }
  }

  open()
  return {
    close() {
      stopped = true
      if (ws) ws.close()
    },
  }
}
