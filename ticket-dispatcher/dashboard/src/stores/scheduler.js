import { appendLiveLogs, liveLogEntries } from '../logSnapshot.js'
import { defineStore } from 'pinia'
import { api, connectWs } from '../api'
import { createRefreshCoordinator } from '../refreshCoordinator'
import { createNavigationDataCoordinator } from '../navigationDataCoordinator'
import { clearBusinessSnapshot, loadBusinessSnapshot, saveBusinessSnapshot } from '../businessSnapshotCache'
import { mergeAccountSummaryDetails } from '../accountSnapshot'
import { applyAuditSnapshot, auditSnapshotSignature } from '../auditSnapshot'
import { trackDataSync, summarizeDataSync, snapshotDataSync, restoreDataSync } from '../dataSync.js'
import { cppPageDataPolicy, isPageDataFresh } from '../pageDataPolicy.js'
import { mergeRevenuePrices } from '../revenueRefresh.js'

const coreRefreshCoordinators = new WeakMap()
const publicTaskRequests = new WeakMap()
const accountDetailsRequests = new WeakMap()
const auditRequests = new WeakMap()
const settingsRequests = new WeakMap()
const adminUserRequests = new WeakMap()
const ticketCatalogRequests = new WeakMap()
const cppRequests = new WeakMap()
const navigationCoordinators = new WeakMap()
const CORE_REFRESH_FALLBACK_MS = 10_000
const CPP_REFRESH_FALLBACK_MS = 10_000

function normalizeCppSnapshot(payload = {}) {
  return {
    business: 'cpp',
    program: payload.program && typeof payload.program === 'object' ? payload.program : {},
    tasks: Array.isArray(payload.tasks) ? payload.tasks : [],
    audit_tasks: Array.isArray(payload.audit_tasks) ? payload.audit_tasks : [],
    accounts: Array.isArray(payload.accounts) ? payload.accounts : [],
    audits: Array.isArray(payload.audits) ? payload.audits : [],
    revenue: Array.isArray(payload.revenue) ? payload.revenue : [],
    catalog: Array.isArray(payload.catalog) ? payload.catalog : [],
    summary: payload.summary && typeof payload.summary === 'object' ? payload.summary : {},
    owners: Array.isArray(payload.owners) ? payload.owners : [],
  }
}

function accountCountsByOwner(accounts) {
  const list = Array.isArray(accounts) ? accounts : Object.values(accounts || {})
  return list.reduce((counts, account) => {
    const ownerId = String(account?.owner_admin_id ?? '')
    if (ownerId) counts[ownerId] = (counts[ownerId] || 0) + 1
    return counts
  }, {})
}

function coalescedRequest(requests, store, refresh) {
  const current = requests.get(store)
  if (current) return current
  let result
  try {
    result = refresh()
  } catch (error) {
    result = Promise.reject(error)
  }
  const request = Promise.resolve(result)
    .finally(() => {
      if (requests.get(store) === request) requests.delete(store)
    })
  requests.set(store, request)
  return request
}

function coreRefreshCoordinator(store) {
  let coordinator = coreRefreshCoordinators.get(store)
  if (!coordinator) {
    coordinator = createRefreshCoordinator(() => store._refreshAllNow())
    coreRefreshCoordinators.set(store, coordinator)
  }
  return coordinator
}

function navigationCoordinator(store) {
  let coordinator = navigationCoordinators.get(store)
  if (!coordinator) {
    coordinator = createNavigationDataCoordinator({
      loadParts: parts => store._loadNavigationPartsNow(parts),
      loadDirectParts: parts => store._loadDirectNavigationPartsNow(parts),
      refreshParts: parts => store._refreshNavigationPartsNow(parts),
      refreshDirectParts: parts => store._refreshDirectNavigationPartsNow(parts),
      getState: part => store.dataSync[part],
    })
    navigationCoordinators.set(store, coordinator)
  }
  return coordinator
}

export const useSchedulerStore = defineStore('scheduler', {
  state: () => ({
    dataSync: {},
    workers: {},
    accounts: {},
    metrics: {},
    events: [],
    workerLogs: {},   // worker_id -> [{ts, line, error}]，实时黑盒日志（环形，限长）
    // 实例中心申请快照：跨路由复用，避免组件重建时先用 Worker 裸数据渲染再跳变。
    publicTasks: [],
    publicTasksLoaded: false,
    // 账号管理会话快照独立于 core，恢复时无需伪装 workers/metrics 也已就绪。
    accountsLoaded: false,
    accountDetailsLoaded: false,
    accountsUpdatedAt: 0,
    coreLoaded: false,
    coreRequestSeq: 0,
    coreAppliedSeq: 0,
    auditLoaded: false,
    auditRequestSeq: 0,
    auditAppliedSeq: 0,
    bhygSettings: null,
    bhygSettingsLoaded: false,
    pushSettings: null,
    navigationSettingsLoaded: false,
    adminUsers: [],
    adminUsersLoaded: false,
    // 管理系统完整快照：跨路由复用，避免邀请码和详情在组件重建时闪回“读取中”。
    managementUsers: [],
    managementUsersLoaded: false,
    managementInvitationCode: '',
    managementXianyuSessions: [],
    managementAccountCounts: {},
    managementLoaded: false,
    managementUpdatedAt: 0,
    ticketCatalog: [],
    ticketCatalogLoaded: false,
    navigationWarmStarted: false,
    navigationFirstLoaded: false,
    navigationWarmLoaded: false,
    navigationGeneratedAt: 0,
    activeNavigationParts: [],
    businessSnapshotOwnerId: '',
    connected: false,
    connectionState: 'connecting',
    error: null,
    started: false,
    refreshTimer: null,
    wsClient: null,
    // 审计数据（提升到 Pinia store，切页面不丢）
    auditResults: [],
    auditApplications: [],
    auditSnapshotSignature: '',
    auditWorkerEvents: [],
    auditOperations: [],
    // 收益金额与本人闲鱼登录态跨路由复用，避免每次进入收益中心重新闪空。
    revenueRows: [],
    revenueCursor: '',
    revenuePrices: [],
    revenueSession: { connected: false, account_name: '', verified_at: 0 },
    revenueLoaded: false,
    revenueUpdatedAt: 0,
    // CPP uses one shared bootstrap snapshot for all five navigation pages.
    cppSnapshot: normalizeCppSnapshot(),
    cppLoaded: false,
    cppUpdatedAt: 0,
    cppError: null,
    cppStarted: false,
    cppRefreshTimer: null,
    cppNavigationRoute: 'console',
    cppTicketCatalog: [],
  }),

  actions: {
    pageSyncState(parts, optionalParts = []) {
      const relevant = optionalParts.filter(part => this.dataSync[part]?.pending || this.dataSync[part]?.error)
      const primary = summarizeDataSync(this.dataSync, parts)
      const extra = summarizeDataSync(this.dataSync, relevant)
      return { ...primary, pending: primary.pending || extra.pending, error: primary.error || extra.error }
    },

    trackPageSync(parts, request) {
      const states = this.dataSync
      return trackDataSync(states, parts, request).finally(() => {
        if (this.dataSync === states) this.persistBusinessSnapshot()
      })
    },

    async start({ superAdmin = false, teamAccess = superAdmin, wsTicket = '', routeName = 'console' } = {}) {
      if (this.started) return this.warmNavigation({ superAdmin, teamAccess, routeName }).catch(() => {})
      this.started = true
      this.connectionState = 'connecting'
      coreRefreshCoordinator(this).start()
      // 实时连接不再等待首轮 REST 数据；慢接口不会让右上角长期显示断开。
      this.wsClient = connectWs(
        (ev) => this.handleEvent(ev),
        (ok, state) => {
          this.connected = ok
          this.connectionState = state || (ok ? 'connected' : 'disconnected')
        },
        { initialTicket: wsTicket, shouldReconnect: () => this.started },
      )
      const preload = this.warmNavigation({ superAdmin, teamAccess, routeName }).catch(() => {})
      preload.finally(() => {
        if (!this.started || this.refreshTimer) return
        this.refreshTimer = setInterval(() => {
          if (document.hidden) return
          this.refreshActiveNavigation().catch(() => {})
        }, CORE_REFRESH_FALLBACK_MS)
      })
      return preload
    },

    stop({ preserveSnapshot = false, preserveCpp = false } = {}) {
      if (preserveSnapshot) this.persistBusinessSnapshot()
      else clearBusinessSnapshot(this.businessSnapshotOwnerId)
      this.started = false
      this.cppStarted = false
      coreRefreshCoordinator(this).stop()
      for (const requests of [publicTaskRequests, accountDetailsRequests, auditRequests, settingsRequests, adminUserRequests, ticketCatalogRequests, cppRequests]) {
        requests.delete(this)
      }
      if (this.refreshTimer) clearInterval(this.refreshTimer)
      this.refreshTimer = null
      if (this.cppRefreshTimer) clearInterval(this.cppRefreshTimer)
      this.cppRefreshTimer = null
      if (this.wsClient) this.wsClient.close()
      this.wsClient = null
      this.connected = false
      this.connectionState = 'idle'
      // 身份视角切换与退出都必须立即清空旧范围数据，避免全量快照短暂残留。
      const coreBarrier = ++this.coreRequestSeq
      this.coreAppliedSeq = coreBarrier
      const auditBarrier = ++this.auditRequestSeq
      this.auditAppliedSeq = auditBarrier
      this.dataSync = preserveCpp && this.dataSync.cpp ? { cpp: this.dataSync.cpp } : {}
      this.workers = {}
      this.accounts = {}
      this.metrics = {}
      this.events = []
      this.workerLogs = {}
      this.publicTasks = []
      this.publicTasksLoaded = false
      this.accountsLoaded = false
      this.accountDetailsLoaded = false
      this.accountsUpdatedAt = 0
      this.coreLoaded = false
      this.auditResults = []
      this.auditApplications = []
      this.auditSnapshotSignature = ''
      this.auditWorkerEvents = []
      this.auditOperations = []
      this.auditLoaded = false
      this.bhygSettings = null
      this.bhygSettingsLoaded = false
      this.pushSettings = null
      this.navigationSettingsLoaded = false
      this.adminUsers = []
      this.adminUsersLoaded = false
      this.ticketCatalog = []
      this.ticketCatalogLoaded = false
      navigationCoordinator(this).invalidate()
      this.navigationWarmStarted = false
      this.navigationFirstLoaded = false
      this.navigationWarmLoaded = false
      this.revenueRows = []
      this.revenueCursor = ''
      this.revenuePrices = []
      this.revenueSession = { connected: false, account_name: '', verified_at: 0 }
      this.revenueLoaded = false
      this.revenueUpdatedAt = 0
      this.managementUsers = []
      this.managementUsersLoaded = false
      this.managementInvitationCode = ''
      this.managementXianyuSessions = []
      this.managementAccountCounts = {}
      this.managementLoaded = false
      this.managementUpdatedAt = 0
      this.businessSnapshotOwnerId = ''
      this.activeNavigationParts = []
      if (!preserveCpp) {
        this.cppSnapshot = normalizeCppSnapshot()
        this.cppLoaded = false
        this.cppUpdatedAt = 0
        this.cppError = null
        this.cppTicketCatalog = []
      }
    },

    restoreBusinessSnapshot(userId) {
      const ownerId = String(userId ?? '')
      if (!ownerId || this.businessSnapshotOwnerId === ownerId) return false
      this.businessSnapshotOwnerId = ownerId
      const snapshot = loadBusinessSnapshot(ownerId)
      if (!snapshot) return false

      const accounts = snapshot.accounts || {}
      if (accounts.loaded) {
        this.accounts = accounts.items && typeof accounts.items === 'object' && !Array.isArray(accounts.items)
          ? { ...accounts.items }
          : {}
        this.accountsLoaded = true
        this.accountDetailsLoaded = Boolean(accounts.detailsLoaded)
        this.accountsUpdatedAt = Number(accounts.updatedAt || 0)
      }
      if (accounts.publicTasksLoaded) {
        this.publicTasks = Array.isArray(accounts.publicTasks) ? accounts.publicTasks : []
        this.publicTasksLoaded = true
      }

      const audit = snapshot.audit || {}
      if (audit.loaded) {
        this.auditResults = Array.isArray(audit.results) ? audit.results : []
        this.auditApplications = Array.isArray(audit.applications) ? audit.applications : []
        this.auditSnapshotSignature = auditSnapshotSignature(this.auditResults, this.auditApplications)
        this.auditLoaded = true
      }

      const revenue = snapshot.revenue || {}
      if (revenue.loaded && revenue.cursor && Array.isArray(revenue.rows)) {
        this.revenueRows = revenue.rows
        this.revenueCursor = revenue.cursor
        this.revenuePrices = Array.isArray(revenue.prices) ? revenue.prices : []
        this.revenueSession = revenue.session || { connected: false, account_name: '', verified_at: 0 }
        this.revenueLoaded = true
        this.revenueUpdatedAt = Number(revenue.updatedAt || 0)
      }

      const management = snapshot.management || {}
      if (management.loaded) {
        this.managementUsers = Array.isArray(management.users) ? management.users : []
        this.managementUsersLoaded = true
        this.managementInvitationCode = String(management.invitationCode || '')
        this.managementXianyuSessions = Array.isArray(management.xianyuSessions) ? management.xianyuSessions : []
        this.managementAccountCounts = management.accountCounts && typeof management.accountCounts === 'object'
          ? { ...management.accountCounts }
          : {}
        this.managementLoaded = true
        this.managementUpdatedAt = Number(management.updatedAt || 0)
      }
      this.adminUsers = Array.isArray(management.adminUsers) ? management.adminUsers : this.adminUsers
      this.adminUsersLoaded = Boolean(management.adminUsersLoaded || this.adminUsersLoaded)
      this.ticketCatalog = Array.isArray(management.ticketCatalog) ? management.ticketCatalog : this.ticketCatalog
      this.ticketCatalogLoaded = Boolean(management.ticketCatalogLoaded || this.ticketCatalogLoaded)
      const cpp = snapshot.cpp || {}
      this.cppTicketCatalog = Array.isArray(cpp.catalog) ? cpp.catalog : []
      if (cpp.loaded && cpp.snapshot) {
        this.cppSnapshot = normalizeCppSnapshot(cpp.snapshot)
        this.cppLoaded = true
        this.cppUpdatedAt = Number(cpp.updatedAt || 0)
        this.cppError = null
      }
      // 旧版本缓存缺少请求记录，只能标记为上次数据，不能直接显示同步成功。
      const legacySync = {
        ...(accounts.detailsLoaded ? { accountDetails: { hasData: true, updatedAt: accounts.updatedAt } } : {}),
        ...(accounts.publicTasksLoaded ? { instances: { hasData: true } } : {}),
        ...(audit.loaded ? { audit: { hasData: true } } : {}),
        ...(revenue.loaded ? { revenue: { hasData: true, updatedAt: revenue.updatedAt } } : {}),
        ...(management.loaded ? { management: { hasData: true, updatedAt: management.updatedAt } } : {}),
        ...(cpp.loaded ? { cpp: { hasData: true, updatedAt: cpp.updatedAt } } : {}),
      }
      const restoredSync = restoreDataSync(snapshot.sync || legacySync)
      if (!this.revenueLoaded) delete restoredSync.revenue
      this.dataSync = { ...this.dataSync, ...restoredSync }
      return true
    },

    persistBusinessSnapshot() {
      if (!this.businessSnapshotOwnerId) return false
      if (this.accountsLoaded || this.coreLoaded) this.managementAccountCounts = accountCountsByOwner(this.accounts)
      return saveBusinessSnapshot(this.businessSnapshotOwnerId, {
        sync: snapshotDataSync(this.dataSync),
        accounts: {
          loaded: this.accountsLoaded || this.coreLoaded,
          detailsLoaded: this.accountDetailsLoaded,
          items: this.accounts,
          publicTasks: this.publicTasks,
          publicTasksLoaded: this.publicTasksLoaded,
          updatedAt: this.accountsUpdatedAt,
        },
        audit: {
          loaded: this.auditLoaded,
          results: this.auditResults,
          applications: this.auditApplications,
        },
        revenue: {
          loaded: this.revenueLoaded,
          rows: this.revenueRows,
          cursor: this.revenueCursor,
          prices: this.revenuePrices,
          session: this.revenueSession,
          updatedAt: this.revenueUpdatedAt,
        },
        management: {
          loaded: this.managementLoaded,
          users: this.managementUsers,
          invitationCode: this.managementInvitationCode,
          xianyuSessions: this.managementXianyuSessions,
          accountCounts: this.managementAccountCounts,
          updatedAt: this.managementUpdatedAt,
          adminUsers: this.adminUsers,
          adminUsersLoaded: this.adminUsersLoaded,
          ticketCatalog: this.ticketCatalog,
          ticketCatalogLoaded: this.ticketCatalogLoaded,
        },
        cpp: {
          loaded: this.cppLoaded,
          snapshot: this.cppSnapshot,
          updatedAt: this.cppUpdatedAt,
          catalog: this.cppTicketCatalog,
        },
      })
    },

    startCpp() {
      if (this.cppStarted) return this.refreshActiveNavigation().catch(() => this.cppSnapshot)
      this.cppStarted = true
      const preload = this.refreshActiveNavigation().catch(() => this.cppSnapshot)
      preload.finally(() => {
        if (!this.cppStarted || this.cppRefreshTimer) return
        this.cppRefreshTimer = setInterval(() => {
          if (document.hidden) return
          this.refreshActiveNavigation().catch(() => {})
        }, CPP_REFRESH_FALLBACK_MS)
      })
      return preload
    },

    refreshCpp({ force = true } = {}) {
      if (!force && this.cppLoaded && isPageDataFresh(this.dataSync.cpp, cppPageDataPolicy(this.cppNavigationRoute))) {
        return Promise.resolve(this.cppSnapshot)
      }
      return coalescedRequest(cppRequests, this, async () => {
        const scope = this.dataSync
        try {
          const [payload, owners] = await this.trackPageSync(['cpp', 'cppCatalog'], () => Promise.all([
            api.cppBootstrap(),
            this.refreshAdminUsers({ force: false }).catch(() => this.adminUsers),
          ]))
          if (this.dataSync !== scope) return this.cppSnapshot
          this.cppSnapshot = normalizeCppSnapshot({
            ...payload,
            owners: Array.isArray(owners) ? owners : [],
          })
          this.cppLoaded = true
          this.cppTicketCatalog = [...this.cppSnapshot.catalog]
          this.cppUpdatedAt = Date.now()
          this.cppError = null
          this.persistBusinessSnapshot()
          return this.cppSnapshot
        } catch (error) {
          if (this.dataSync !== scope) return this.cppSnapshot
          this.cppError = error.message || String(error)
          if (!this.cppLoaded) this.cppLoaded = true
          throw error
        }
      })
    },

    async refreshAfterCppActivityDeletion() {
      const pending = cppRequests.get(this)
      if (pending) await pending.catch(() => {})
      return this.refreshCpp({ force: true })
    },

    async warmNavigation({ superAdmin = false, teamAccess = superAdmin, routeName = 'console' } = {}) {
      this.navigationWarmStarted = true
      const result = await navigationCoordinator(this).warm({ superAdmin, teamAccess, routeName })
      this.navigationFirstLoaded = navigationCoordinator(this).firstReady()
      this.navigationWarmLoaded = navigationCoordinator(this).allReady({ superAdmin, teamAccess })
      return result
    },

    ensureNavigationParts(parts, options = {}) {
      return navigationCoordinator(this).ensure(parts, options)
    },

    invalidateNavigationParts(parts) {
      for (const part of parts) {
        if (this.dataSync[part]) {
          this.dataSync[part].cached = true
          this.dataSync[part].updatedAt = 0
        }
      }
    },

    setCppNavigationRoute(routeName) {
      this.cppNavigationRoute = routeName || 'console'
    },

    setActiveNavigationParts(parts) {
      this.activeNavigationParts = [...new Set(Array.isArray(parts) ? parts.filter(Boolean) : [])]
      navigationCoordinator(this).setActiveParts(this.activeNavigationParts)
    },

    refreshActiveNavigation(options = {}) {
      if (this.cppStarted && this.cppNavigationRoute !== 'management') return this.refreshCpp({ force: Boolean(options.force) })
      return navigationCoordinator(this).refreshActive(options)
    },

    async _loadNavigationPartsNow(parts) {
      const covered = [...new Set(parts.flatMap(part => part === 'management'
          ? ['management', 'adminUsers', 'ticketCatalog'] : [part]))]
      const scope = this.dataSync
      return this.trackPageSync(covered, async () => {
        const cursor = parts.includes('revenue') ? this.revenueCursor : undefined
        const payload = await api.navigationBootstrap(parts, cursor)
        if (this.dataSync === scope) this.applyNavigationBootstrap(payload)
        return payload
      })
    },

    async _loadDirectNavigationPartsNow(parts) {
      if (parts.includes('accountDetails')) await this.refreshAccountDetails()
      if (parts.includes('cppCatalog')) {
        const scope = this.dataSync
        const catalog = await this.trackPageSync(['cppCatalog'], () => api.cppTicketCatalog())
        if (this.dataSync !== scope) return
        this.cppTicketCatalog = catalog
        this.persistBusinessSnapshot()
      }
    },

    async _refreshNavigationPartsNow(parts) {
      if (!parts.length) return
      return this._loadNavigationPartsNow(parts)
    },

    async _refreshDirectNavigationPartsNow(parts) {
      return this._loadDirectNavigationPartsNow(parts)
    },

    applyNavigationBootstrap(payload = {}) {
      const parts = payload.parts || {}
      const coveredParts = new Set(Array.isArray(payload.covered_parts) ? payload.covered_parts : [])
      let auditChanged = false
      if (parts.core) {
        this.workers = parts.core.workers || {}
        this.accounts = mergeAccountSummaryDetails(this.accounts, parts.core.accounts)
        this.metrics = parts.core.metrics || {}
        this.accountsLoaded = true
        this.accountsUpdatedAt = Number(payload.generated_at || 0) * 1000 || Date.now()
        this.coreLoaded = true
        this.error = null
      }
      if (parts.instances) {
        this.publicTasks = Array.isArray(parts.instances.tasks) ? parts.instances.tasks : []
        this.publicTasksLoaded = true
      }
      if (parts.settings) {
        this.pushSettings = parts.settings.push || null
        if (parts.settings.bhyg) {
          this.bhygSettings = parts.settings.bhyg
          this.bhygSettingsLoaded = true
        }
        this.navigationSettingsLoaded = true
      }
      if (parts.audit) {
        // 相同快照保留原数组引用，避免兜底轮询触发审计页整套派生计算。
        auditChanged = applyAuditSnapshot(this, parts.audit)
        this.auditLoaded = true
      }
      if (parts.revenue?.cursor) {
        const revenue = parts.revenue
        if (revenue.full) {
          this.revenueRows = revenue.rows
        } else if (revenue.rows.length || revenue.removed_rows.length) {
          const rows = new Map(this.revenueRows.map(row => [row.job_id, row]))
          for (const key of revenue.removed_rows) rows.delete(key)
          for (const row of revenue.rows) rows.set(row.job_id, row)
          this.revenueRows = [...rows.values()]
        }
        if (revenue.full || revenue.orders.length || revenue.removed_orders.length) {
          const removed = new Set(revenue.removed_orders)
          this.revenuePrices = mergeRevenuePrices(
            this.revenuePrices.filter(price => !removed.has(price.order_id)),
            revenue.orders,
            { partial: !revenue.full },
          )
        }
        this.revenueCursor = revenue.cursor
        this.revenueSession = revenue.session || { connected: false, account_name: '', verified_at: 0 }
        this.revenueLoaded = true
        this.revenueUpdatedAt = Number(payload.generated_at || 0) * 1000 || Date.now()
      }
      if (parts.management) {
        const management = parts.management
        this.managementUsers = Array.isArray(management.users) ? management.users : []
        this.managementUsersLoaded = true
        this.managementInvitationCode = String(management.invitation_code || '')
        this.managementXianyuSessions = Array.isArray(management.xianyu_sessions) ? management.xianyu_sessions : []
        this.revenueSession = management.xianyu_session || { connected: false, account_name: '', verified_at: 0 }
        this.ticketCatalog = Array.isArray(management.ticket_catalog) ? management.ticket_catalog : []
        this.ticketCatalogLoaded = true
        this.managementLoaded = true
        this.managementUpdatedAt = Number(payload.generated_at || 0) * 1000 || Date.now()
        if (coveredParts.has('adminUsers')) {
          this.adminUsers = this.managementUsers.map(user => ({
            id: user.id,
            username: user.username,
            role: user.role,
            agent_level: user.agent_level,
            parent_admin_id: user.parent_admin_id,
            parent_admin_name: user.parent_admin_name,
            active: user.active,
          }))
          this.adminUsersLoaded = true
        }
      }
      if (parts.adminUsers) {
        this.adminUsers = Array.isArray(parts.adminUsers) ? parts.adminUsers : []
        this.adminUsersLoaded = true
      }
      if (parts.ticketCatalog) {
        this.ticketCatalog = Array.isArray(parts.ticketCatalog) ? parts.ticketCatalog : []
        this.ticketCatalogLoaded = true
      }
      this.navigationGeneratedAt = Math.max(
        this.navigationGeneratedAt,
        Number(payload.generated_at || 0),
      )
      if (auditChanged || ['core', 'instances', 'revenue', 'management', 'adminUsers', 'ticketCatalog'].some(part => parts[part])) {
        this.persistBusinessSnapshot()
      }
    },

    async refreshAfterActivityDeletion(workerIds = []) {
      for (const workerId of workerIds) delete this.workerLogs[workerId]
      // 等待删除前发出的读取结束，再发起新读取，避免合并到旧请求后恢复旧活动。
      await Promise.allSettled([accountDetailsRequests, publicTaskRequests, auditRequests, ticketCatalogRequests]
        .map(requests => requests.get(this)).filter(Boolean))
      await this.ensureNavigationParts(['revenue'], { force: false })
      await Promise.all([
        this.refreshAccountDetails(), this.refreshPublicTasks(), this.refreshAudit(),
        this.refreshTicketCatalog({ force: true }), this.refreshAll(),
        this.ensureNavigationParts(['revenue'], { force: true }),
      ])
      this.persistBusinessSnapshot()
    },

    refreshAll() {
      return coreRefreshCoordinator(this).request()
    },

    async _refreshAllNow() {
      const requestSeq = ++this.coreRequestSeq
      try {
        const payload = await this.trackPageSync(['core'], () => api.navigationBootstrap(['core']))
        const core = payload.parts?.core || {}
        if (requestSeq >= this.coreAppliedSeq) {
          this.coreAppliedSeq = requestSeq
          this.workers = core.workers || {}
          this.accounts = mergeAccountSummaryDetails(this.accounts, core.accounts)
          this.metrics = core.metrics || {}
          this.accountsLoaded = true
          this.accountsUpdatedAt = Date.now()
          this.coreLoaded = true
          this.error = null
          this.persistBusinessSnapshot()
        }
      } catch (e) {
        if (requestSeq >= this.coreAppliedSeq) {
          this.coreAppliedSeq = requestSeq
          this.coreLoaded = true
          this.error = e.message || String(e)
        }
      }
    },

    refreshAccountDetails() {
      return coalescedRequest(accountDetailsRequests, this, () => this._refreshAccountDetailsNow())
    },

    async _refreshAccountDetailsNow() {
      const scope = this.dataSync
      const accounts = await this.trackPageSync(['accountDetails'], () => api.accounts())
      if (this.dataSync !== scope) return this.accounts
      this.accounts = accounts && typeof accounts === 'object' && !Array.isArray(accounts)
        ? accounts
        : {}
      this.accountsLoaded = true
      this.accountDetailsLoaded = true
      this.accountsUpdatedAt = Date.now()
      this.persistBusinessSnapshot()
      return this.accounts
    },

    refreshPublicTasks({ force = true } = {}) {
      if (!force) {
        return this.ensureNavigationParts(['instances']).then(() => this.publicTasks)
      }
      return coalescedRequest(publicTaskRequests, this, async () => {
        const scope = this.dataSync
        try {
          const response = await this.trackPageSync(['instances'], () => api.adminPublicTasks(2000))
          if (this.dataSync !== scope) return this.publicTasks
          this.publicTasks = Array.isArray(response.tasks) ? response.tasks : []
          this.publicTasksLoaded = true
          this.persistBusinessSnapshot()
        } catch (error) {
          if (this.dataSync !== scope) return this.publicTasks
          this.publicTasksLoaded = true
          throw error
        }
        return this.publicTasks
      })
    },

    refreshNavigationSettings({ superAdmin = false, force = true } = {}) {
      if (!force) {
        return this.ensureNavigationParts(['settings']).then(() => ({
          push: this.pushSettings,
          bhyg: this.bhygSettings,
        }))
      }
      return coalescedRequest(settingsRequests, this, () => this.trackPageSync(['settings'], async () => {
        const scope = this.dataSync
        const pushRequest = api.pushSettings()
        const bhygRequest = superAdmin ? api.bhygSettings() : Promise.resolve(null)
        const [pushResult, bhygResult] = await Promise.allSettled([pushRequest, bhygRequest])
        if (this.dataSync !== scope) return { push: this.pushSettings, bhyg: this.bhygSettings }
        if (pushResult.status === 'fulfilled') this.pushSettings = pushResult.value
        if (superAdmin && bhygResult.status === 'fulfilled') {
          this.bhygSettings = bhygResult.value
          this.bhygSettingsLoaded = true
        }
        this.navigationSettingsLoaded = true
        const failure = [pushResult, bhygResult].find(result => result.status === 'rejected')
        if (failure) throw failure.reason
        return { push: this.pushSettings, bhyg: this.bhygSettings }
      }))
    },

    refreshAdminUsers({ force = true } = {}) {
      if (!force) {
        return this.ensureNavigationParts(['adminUsers']).then(() => this.adminUsers)
      }
      return coalescedRequest(adminUserRequests, this, async () => {
        const scope = this.dataSync
        try {
          const users = await this.trackPageSync(['adminUsers'], () => api.adminUsers())
          if (this.dataSync !== scope) return this.adminUsers
          this.adminUsers = users
          this.adminUsersLoaded = true
          this.persistBusinessSnapshot()
        } catch (error) {
          if (this.dataSync !== scope) return this.adminUsers
          this.adminUsersLoaded = true
          throw error
        }
        return this.adminUsers
      })
    },

    refreshTicketCatalog({ force = true } = {}) {
      if (!force) {
        return this.ensureNavigationParts(['ticketCatalog']).then(() => this.ticketCatalog)
      }
      return coalescedRequest(ticketCatalogRequests, this, async () => {
        const scope = this.dataSync
        try {
          const catalog = await this.trackPageSync(['ticketCatalog'], () => api.adminTicketCatalog())
          if (this.dataSync !== scope) return this.ticketCatalog
          this.ticketCatalog = catalog
          this.ticketCatalogLoaded = true
          this.persistBusinessSnapshot()
        } catch (error) {
          if (this.dataSync !== scope) return this.ticketCatalog
          this.ticketCatalogLoaded = true
          throw error
        }
        return this.ticketCatalog
      })
    },

    refreshManagement({ force = true } = {}) {
      return Promise.all([
        this.refreshAdminUsers({ force }),
        this.refreshTicketCatalog({ force }),
      ])
    },

    /** 拉审计历史（切页面不丢，定时刷新用） */
    refreshAudit({ force = true } = {}) {
      if (!force) {
        return this.ensureNavigationParts(['audit'])
      }
      return coalescedRequest(auditRequests, this, () => this._refreshAuditNow())
    },

    async _refreshAuditNow() {
      const requestSeq = ++this.auditRequestSeq
      try {
        // 完整生命周期包含总申请、已启动、已结束执行与成功订单，供页面按活动批次聚合。
        const payload = await this.trackPageSync(['audit'], () => api.navigationBootstrap(['audit']))
        const audit = payload.parts?.audit || {}
        const results = Array.isArray(audit.results) ? audit.results : []
        const applications = Array.isArray(audit.applications) ? audit.applications : []
        if (requestSeq >= this.auditAppliedSeq) {
          this.auditAppliedSeq = requestSeq
          const changed = applyAuditSnapshot(this, { results, applications })
          const firstSuccess = !this.auditLoaded
          this.auditLoaded = true
          if (changed || firstSuccess) this.persistBusinessSnapshot()
        }
      } catch (e) {
        if (requestSeq >= this.auditAppliedSeq) {
          this.auditAppliedSeq = requestSeq
          this.auditLoaded = true
        }
      }
    },

    applyAuditCleared(metrics = {}) {
      // 让清空前已经发出的慢请求全部失效，避免旧数据晚到后短暂闪回。
      const auditBarrier = ++this.auditRequestSeq
      this.auditAppliedSeq = auditBarrier
      const coreBarrier = ++this.coreRequestSeq
      this.coreAppliedSeq = coreBarrier
      this.auditResults = []
      this.auditApplications = []
      this.auditSnapshotSignature = auditSnapshotSignature([], [])
      this.auditWorkerEvents = []
      this.auditOperations = []
      this.metrics = metrics
      this.auditLoaded = true
      this.coreLoaded = true
      this.persistBusinessSnapshot()
    },

    handleEvent(ev) {
      // worker_log：实时黑盒日志，单独进环形缓冲，不进通用事件流、不触发刷新
      if (ev.type === 'worker_log') {
        this.appendLogs(ev.worker_id, liveLogEntries(ev))
        return
      }
      this.events.push(ev)
      if (this.events.length > 500) this.events.shift()
      // worker_error 也镜像进该 worker 的日志缓冲（红色标记）
      if (ev.type === 'worker_error') {
        this.appendLogs(ev.worker_id, [{ ts: ev.ts, line: `[错误] ${ev.reason}: ${ev.detail || ''}`, error: true }])
      }
      // 派发/结果/worker 变化 → 立即刷新 worker 状态
      if (['job_dispatched', 'job_started', 'job_result', 'worker_stop_requested',
           'worker_registered', 'worker_offline', 'worker_error',
           'worker_declared', 'worker_deleted', 'worker_pause_requested',
           'worker_resume_requested', 'public_task_submitted',
           'public_task_update_requested', 'public_task_updated',
               'public_task_approved', 'public_task_rejected',
               'cloud_instance_created', 'cloud_instance_create_failed',
           'public_task_redispatched', 'public_task_cloud_released',
           'public_task_deleted', 'admin_operation',
           'account_refreshed', 'public_user_login',
           'public_tasks_approved_all',
           'public_tasks_cloud_release_all'].includes(ev.type)) {
        this.refreshAll()
      }
      if (ev.type === 'cpp_activity_deleted' && (this.cppLoaded || this.cppStarted)) {
        this.refreshAfterCppActivityDeletion().catch(() => {})
      } else if (ev.type === 'activity_deleted') {
        this.refreshAfterActivityDeletion(ev.worker_ids || []).catch(() => {})
      } else if (ev.type === 'audit_cleared') {
        this.applyAuditCleared(ev.metrics || {})
        this.refreshAudit()
        this.refreshAll()
      } else if (ev.type === 'job_result') {
        this.refreshAudit()
      }
    },

    appendLogs(workerId, entries) {
      if (!workerId || !entries.length) return
      this.workerLogs[workerId] = appendLiveLogs(this.workerLogs[workerId] || [], entries)
    },
  },
})
