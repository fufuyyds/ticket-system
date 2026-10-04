import { defineStore } from 'pinia'
import { api, connectWs } from '../api'
import { createRefreshCoordinator } from '../refreshCoordinator'
import { createNavigationDataCoordinator } from '../navigationDataCoordinator'
import { clearBusinessSnapshot, loadBusinessSnapshot, saveBusinessSnapshot } from '../businessSnapshotCache'
import { mergeAccountSummaryDetails } from '../accountSnapshot'
import { applyAuditSnapshot, auditSnapshotSignature } from '../auditSnapshot'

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
    })
    navigationCoordinators.set(store, coordinator)
  }
  return coordinator
}

export const useSchedulerStore = defineStore('scheduler', {
  state: () => ({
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
  }),

  actions: {
    async start({ superAdmin = false, teamAccess = superAdmin, wsTicket = '', routeName = 'console' } = {}) {
      if (this.started) return this.warmNavigation({ superAdmin, teamAccess, routeName })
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
      const preload = this.warmNavigation({ superAdmin, teamAccess, routeName })
      preload.finally(() => {
        if (!this.started || this.refreshTimer) return
        this.refreshTimer = setInterval(() => {
          if (document.hidden) return
          this.refreshActiveNavigation()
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
      if (revenue.loaded) {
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
      if (cpp.loaded && cpp.snapshot) {
        this.cppSnapshot = normalizeCppSnapshot(cpp.snapshot)
        this.cppLoaded = true
        this.cppUpdatedAt = Number(cpp.updatedAt || 0)
        this.cppError = null
      }
      return true
    },

    persistBusinessSnapshot() {
      if (!this.businessSnapshotOwnerId) return false
      if (this.accountsLoaded || this.coreLoaded) this.managementAccountCounts = accountCountsByOwner(this.accounts)
      return saveBusinessSnapshot(this.businessSnapshotOwnerId, {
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
        },
      })
    },

    startCpp() {
      if (this.cppStarted) return this.refreshCpp({ force: false })
      this.cppStarted = true
      const preload = this.refreshCpp({ force: !this.cppLoaded }).catch(() => this.cppSnapshot)
      preload.finally(() => {
        if (!this.cppStarted || this.cppRefreshTimer) return
        this.cppRefreshTimer = setInterval(() => {
          if (document.hidden) return
          this.refreshCpp({ force: true, silent: true }).catch(() => {})
        }, CPP_REFRESH_FALLBACK_MS)
      })
      return preload
    },

    refreshCpp({ force = true } = {}) {
      if (!force && this.cppLoaded) return Promise.resolve(this.cppSnapshot)
      return coalescedRequest(cppRequests, this, async () => {
        try {
          const [payload, owners] = await Promise.all([
            api.cppBootstrap(),
            api.adminUsers().catch(() => []),
          ])
          this.cppSnapshot = normalizeCppSnapshot({
            ...payload,
            owners: Array.isArray(owners) ? owners : [],
          })
          this.cppLoaded = true
          this.cppUpdatedAt = Date.now()
          this.cppError = null
          this.persistBusinessSnapshot()
          return this.cppSnapshot
        } catch (error) {
          this.cppError = error.message || String(error)
          if (!this.cppLoaded) this.cppLoaded = true
          throw error
        }
      })
    },

    async warmNavigation({ superAdmin = false, teamAccess = superAdmin, routeName = 'console' } = {}) {
      this.navigationWarmStarted = true
      const result = await navigationCoordinator(this).warm({ superAdmin, teamAccess, routeName })
      this.navigationFirstLoaded = navigationCoordinator(this).firstReady()
      this.navigationWarmLoaded = navigationCoordinator(this).allReady({ superAdmin, teamAccess })
      return result
    },

    ensureNavigationParts(parts) {
      return navigationCoordinator(this).ensure(parts)
    },

    setActiveNavigationParts(parts) {
      this.activeNavigationParts = [...new Set(Array.isArray(parts) ? parts.filter(Boolean) : [])]
      navigationCoordinator(this).setActiveParts(this.activeNavigationParts)
    },

    refreshActiveNavigation() {
      return navigationCoordinator(this).refreshActive()
    },

    async _loadNavigationPartsNow(parts) {
      const payload = await api.navigationBootstrap(parts)
      this.applyNavigationBootstrap(payload)
      return payload
    },

    async _loadDirectNavigationPartsNow(parts) {
      if (parts.includes('accountDetails')) await this.refreshAccountDetails()
    },

    async _refreshNavigationPartsNow(parts) {
      if (!parts.length) return
      const payload = await api.navigationBootstrap(parts)
      this.applyNavigationBootstrap(payload)
      return payload
    },

    async _refreshDirectNavigationPartsNow(parts) {
      if (parts.includes('accountDetails')) await this.refreshAccountDetails()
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
      if (parts.revenue) {
        const audit = parts.revenue.audit || {}
        applyAuditSnapshot(this, audit)
        this.auditLoaded = true
        this.revenueSession = parts.revenue.session || { connected: false, account_name: '', verified_at: 0 }
        this.revenuePrices = Array.isArray(parts.revenue.orders) ? parts.revenue.orders : []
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

    refreshAll() {
      return coreRefreshCoordinator(this).request()
    },

    async _refreshAllNow() {
      const requestSeq = ++this.coreRequestSeq
      try {
        const payload = await api.navigationBootstrap(['core'])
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
      const accounts = await api.accounts()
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
        if (this.publicTasksLoaded) return Promise.resolve(this.publicTasks)
        return this.ensureNavigationParts(['instances']).then(() => this.publicTasks)
      }
      return coalescedRequest(publicTaskRequests, this, async () => {
        try {
          const response = await api.adminPublicTasks(1000)
          this.publicTasks = Array.isArray(response.tasks) ? response.tasks : []
          this.publicTasksLoaded = true
          this.persistBusinessSnapshot()
        } catch (error) {
          this.publicTasksLoaded = true
          throw error
        }
        return this.publicTasks
      })
    },

    refreshNavigationSettings({ superAdmin = false, force = true } = {}) {
      if (!force) {
        if (this.navigationSettingsLoaded) {
          return Promise.resolve({ push: this.pushSettings, bhyg: this.bhygSettings })
        }
        return this.ensureNavigationParts(['settings']).then(() => ({
          push: this.pushSettings,
          bhyg: this.bhygSettings,
        }))
      }
      return coalescedRequest(settingsRequests, this, async () => {
        const pushRequest = api.pushSettings()
        const bhygRequest = superAdmin ? api.bhygSettings() : Promise.resolve(null)
        const [pushResult, bhygResult] = await Promise.allSettled([pushRequest, bhygRequest])
        if (pushResult.status === 'fulfilled') this.pushSettings = pushResult.value
        if (superAdmin && bhygResult.status === 'fulfilled') {
          this.bhygSettings = bhygResult.value
          this.bhygSettingsLoaded = true
        }
        this.navigationSettingsLoaded = true
        const failure = [pushResult, bhygResult].find(result => result.status === 'rejected')
        if (failure) throw failure.reason
        return { push: this.pushSettings, bhyg: this.bhygSettings }
      })
    },

    refreshAdminUsers({ force = true } = {}) {
      if (!force) {
        if (this.adminUsersLoaded) return Promise.resolve(this.adminUsers)
        return this.ensureNavigationParts(['adminUsers']).then(() => this.adminUsers)
      }
      return coalescedRequest(adminUserRequests, this, async () => {
        try {
          this.adminUsers = await api.adminUsers()
          this.adminUsersLoaded = true
          this.persistBusinessSnapshot()
        } catch (error) {
          this.adminUsersLoaded = true
          throw error
        }
        return this.adminUsers
      })
    },

    refreshTicketCatalog({ force = true } = {}) {
      if (!force) {
        if (this.ticketCatalogLoaded) return Promise.resolve(this.ticketCatalog)
        return this.ensureNavigationParts(['ticketCatalog']).then(() => this.ticketCatalog)
      }
      return coalescedRequest(ticketCatalogRequests, this, async () => {
        try {
          this.ticketCatalog = await api.adminTicketCatalog()
          this.ticketCatalogLoaded = true
          this.persistBusinessSnapshot()
        } catch (error) {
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
        if (this.auditLoaded) return Promise.resolve()
        return this.ensureNavigationParts(['audit'])
      }
      return coalescedRequest(auditRequests, this, () => this._refreshAuditNow())
    },

    async _refreshAuditNow() {
      const requestSeq = ++this.auditRequestSeq
      try {
        // 完整生命周期包含总申请、已启动、已结束执行与成功订单，供页面按活动批次聚合。
        const payload = await api.navigationBootstrap(['audit'])
        const audit = payload.parts?.audit || {}
        const results = Array.isArray(audit.results) ? audit.results : []
        const applications = Array.isArray(audit.applications) ? audit.applications : []
        if (requestSeq >= this.auditAppliedSeq) {
          this.auditAppliedSeq = requestSeq
          const changed = applyAuditSnapshot(this, { results, applications })
          this.auditLoaded = true
          if (changed) this.persistBusinessSnapshot()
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
        this.appendLogs(ev.worker_id, (ev.lines || []).map(line => ({ ts: ev.ts, line })))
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
      if (ev.type === 'audit_cleared') {
        this.applyAuditCleared(ev.metrics || {})
        this.refreshAudit()
        this.refreshAll()
      } else if (ev.type === 'job_result') {
        this.refreshAudit()
      }
    },

    appendLogs(workerId, entries) {
      if (!workerId || !entries.length) return
      const buf = this.workerLogs[workerId] || []
      buf.push(...entries)
      // 与持久化日志接口上限一致，避免高频重试把成功后的尾部原文挤掉。
      if (buf.length > 1000) buf.splice(0, buf.length - 1000)
      this.workerLogs[workerId] = buf
    },
  },
})
