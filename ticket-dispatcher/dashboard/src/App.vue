<template>
  <div class="app">
    <a v-if="showAdminChrome" class="skip-link" href="#main-content">跳到主要内容</a>
    <header v-if="showAdminChrome" class="admin-tabs">
      <router-link class="admin-brand" to="/" aria-label="票务后台首页">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v3a2 2 0 0 0 0 4v3a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-3a2 2 0 0 0 0-4V7Z"/><path d="M14 5v3m0 3v2m0 3v3"/></svg>
        <span>票务后台</span>
      </router-link>
      <nav class="admin-nav" aria-label="管理端导航">
        <router-link v-for="t in tabs" :key="t.to" :to="t.to" :class="{active: isActive(t.to)}" :aria-current="isActive(t.to) ? 'page' : undefined">
          <span class="tab-icon" aria-hidden="true" v-html="t.icon"></span>
          {{ t.label }}
        </router-link>
      </nav>
      <div ref="accountMenuRoot" class="admin-session">
        <span class="session-connection" :class="connectionState" role="status" :aria-label="`服务${connectionLabel}`" :title="`服务${connectionLabel}`"><span class="conn-dot" aria-hidden="true"></span></span>
        <button ref="accountMenuTrigger" class="account-menu-trigger" type="button" :class="{ open: accountMenuOpen }" :aria-expanded="accountMenuOpen" aria-controls="admin-account-menu" aria-label="打开账号菜单" @click="toggleAccountMenu">
          <span class="session-avatar" aria-hidden="true">{{ userInitial }}</span>
          <span class="session-username">{{ auth.state.user?.username || '管理员' }}</span>
          <svg class="session-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m7 10 5 5 5-5"/></svg>
        </button>
        <Transition name="session-menu">
          <section v-if="accountMenuOpen" id="admin-account-menu" class="account-menu" aria-label="当前账号">
            <div class="account-menu-profile"><span class="session-avatar" aria-hidden="true">{{ userInitial }}</span><span><strong>{{ auth.state.user?.username || '管理员' }}</strong><small>{{ userRoleLabel }}</small></span></div>
            <div class="account-menu-connection" :class="connectionState"><span class="conn-dot" aria-hidden="true"></span>服务{{ connectionLabel }}</div>
            <button ref="accountLogoutButton" class="logout-button" type="button" :disabled="loggingOut" @click="logout"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 5H5v14h4M10 12h10m-4-4 4 4-4 4"/></svg>{{ loggingOut ? '退出中…' : '退出登录' }}</button>
          </section>
        </Transition>
      </div>
    </header>

    <main id="main-content" :class="mainClass" tabindex="-1">
      <router-view v-slot="{ Component }">
        <KeepAlive :max="5">
          <component :is="activePage(Component)" />
        </KeepAlive>
      </router-view>
    </main>
    <UiConfirmDialog />
  </div>
</template>

<script setup>
import { computed, defineAsyncComponent, nextTick, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { createAdminPresence } from './adminPresence.js'
import { useSchedulerStore } from './stores/scheduler'
import { takeWsTicket, useAdminAuth } from './auth'
import { api } from './api'
import UiConfirmDialog from './components/UiConfirmDialog.vue'
import { useBusinessMode } from './businessMode.js'

const CppAdminPage = defineAsyncComponent(() => import('./components/CppAdminPage.vue'))
const CppAuditPanel = defineAsyncComponent(() => import('./components/CppAuditPanel.vue'))
const CppRevenueCenter = defineAsyncComponent(() => import('./components/CppRevenueCenter.vue'))
const CppWorkerConsole = defineAsyncComponent(() => import('./components/CppWorkerConsole.vue'))

const route = useRoute()
const router = useRouter()
const store = useSchedulerStore()
const auth = useAdminAuth()
const { business } = useBusinessMode()
const accountMenuRoot = ref(null)
const accountMenuTrigger = ref(null)
const accountLogoutButton = ref(null)
const accountMenuOpen = ref(false)
const loggingOut = ref(false)
const userInitial = computed(() => Array.from(auth.state.user?.username || '管理员')[0])
const userRoleLabel = computed(() => auth.isViewingAsLevelOne.value ? '一级代理视角'
  : auth.state.user?.role === 'super_admin' ? '超级管理员'
    : Number(auth.state.user?.agent_level || 1) === 2 ? '二级代理' : '一级代理')
let activeSessionScope = ''
let activeBusiness = ''
let presenceUserId = ''
const presence = createAdminPresence({
  send: ({ clientId, active, keepalive }) => api.authPresence(
    clientId,
    active,
    { keepalive },
  ),
})
const connectionState = computed(() => business.value === 'cpp' ? 'connected' : store.connectionState)
const connectionLabel = computed(() => ({
  connected: '已连接',
  connecting: '连接中',
  disconnected: '断开',
}[connectionState.value] || '连接中'))
const isAuthRoute = computed(() => ['login', 'register', 'forgot-password'].includes(route.name))
const isStandaloneRoute = computed(() => isAuthRoute.value)
const showAdminChrome = computed(() => !isStandaloneRoute.value && auth.authenticated.value)
const isConsoleRoute = computed(() => ['console', 'console-instances', 'console-settings'].includes(route.name))
const mainClass = computed(() => {
  if (isStandaloneRoute.value) return 'standalone-content'
  return ['admin-content', { 'console-admin-content': isConsoleRoute.value }]
})

const tabs = computed(() => {
  const result = [
    { to: '/', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><rect x="4" y="5" width="16" height="11" rx="2"/><path d="M9 20h6M12 16v4"/></svg>', label: '任务调度' },
    { to: '/accounts', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M20 21a8 8 0 0 0-16 0"/><circle cx="12" cy="7" r="4"/></svg>', label: '账号管理' },
    { to: '/audit', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M5 20V10M12 20V4M19 20v-7"/></svg>', label: '活动复盘' },
    { to: '/revenue', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M6 4h12M6 20h12M8 8l4 4 4-4M12 12v8"/></svg>', label: '收益看板' },
    { to: '/management', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M4 8h6m4 0h6M4 16h10m4 0h2"/><circle cx="12" cy="8" r="2"/><circle cx="16" cy="16" r="2"/></svg>', label: '管理中心' },
  ]
  return result
})

function isActive(to) {
  if (to === '/') return isConsoleRoute.value
  return route.path.startsWith(to)
}

function activePage(defaultComponent) {
  if (business.value === 'cpp' && isConsoleRoute.value) return CppWorkerConsole
  if (business.value === 'cpp' && route.name === 'audit') return CppAuditPanel
  if (business.value === 'cpp' && route.name === 'revenue') return CppRevenueCenter
  if (business.value === 'cpp' && !isStandaloneRoute.value && route.name !== 'management') return CppAdminPage
  return defaultComponent
}

// 传输生命周期只响应身份与业务切换，页面请求状态变化不应再次启动加载。
watch(() => [auth.state.ready, auth.authenticated.value, auth.state.user?.id, auth.perspective.value, business.value, isStandaloneRoute.value], () => {
  if (!auth.state.ready) return
  if (!isStandaloneRoute.value && auth.authenticated.value) {
    const currentUserId = String(auth.state.user.id)
    if (presenceUserId !== currentUserId) {
      presence.stop({ notify: Boolean(presenceUserId) })
      presenceUserId = currentUserId
      presence.start()
    }
    if (business.value === 'cpp') {
      const sessionScope = `${auth.state.user.id}:${auth.perspective.value}`
      if (activeBusiness === 'bilibili') {
        // Stop the B站 transport while retaining both business snapshots for
        // an instant return to either business.
        store.stop({ preserveSnapshot: true, preserveCpp: true })
        store.restoreBusinessSnapshot(sessionScope)
      } else if (activeSessionScope && activeSessionScope !== sessionScope) {
        store.stop()
        store.restoreBusinessSnapshot(sessionScope)
      } else if (!activeSessionScope) {
        store.restoreBusinessSnapshot(sessionScope)
      }
      activeSessionScope = sessionScope
      activeBusiness = 'cpp'
      store.setCppNavigationRoute(String(route.name || 'console'))
      store.setActiveNavigationParts(route.name === 'management' ? ['management', 'cppCatalog'] : [])
      store.startCpp()
      return
    }
    const sessionScope = `${auth.state.user.id}:${auth.perspective.value}`
    if (activeSessionScope && activeSessionScope !== sessionScope) store.stop()
    if (activeBusiness === 'cpp') {
      store.stop({ preserveSnapshot: true, preserveCpp: true })
      store.restoreBusinessSnapshot(sessionScope)
    }
    activeSessionScope = sessionScope
    activeBusiness = 'bilibili'
    store.restoreBusinessSnapshot(sessionScope)
    // 登录或续期自带的票据是按真实身份签发的；降权视角需重新申请受限票据。
    if (auth.isViewingAsLevelOne.value) takeWsTicket()
    store.start({
      superAdmin: auth.isSuperAdmin.value,
      teamAccess: auth.canViewTeam.value,
      wsTicket: takeWsTicket(),
      routeName: String(route.name || 'console'),
    })
  } else {
    presence.stop({ notify: false })
    presenceUserId = ''
    activeSessionScope = ''
    activeBusiness = ''
    store.stop()
  }
}, { immediate: true })

watch(
  () => [route.name, auth.state.ready, auth.authenticated.value, business.value],
  () => {
    if (!auth.state.ready || !auth.authenticated.value || isStandaloneRoute.value) {
      store.setActiveNavigationParts([])
      return
    }
    if (business.value === 'cpp') {
      store.setCppNavigationRoute(String(route.name || 'console'))
      const parts = route.name === 'management' ? ['management', 'cppCatalog'] : []
      store.setActiveNavigationParts(parts)
      void (parts.length ? store.ensureNavigationParts(parts) : store.refreshCpp({ force: false })).catch(() => {})
      return
    }
    const parts = [...(route.meta.navigationParts || [])]
    if (auth.canViewTeam.value && ['accounts', 'console-instances'].includes(route.name)) parts.push('adminUsers')
    if (auth.isSuperAdmin.value && route.name === 'accounts') parts.push('ticketCatalog')
    store.setActiveNavigationParts(parts)
    void store.ensureNavigationParts(parts).catch(() => {})
  },
  { immediate: true },
)

async function logout() {
  if (loggingOut.value) return
  loggingOut.value = true
  try {
    presence.stop()
    presenceUserId = ''
    store.stop()
    await api.authLogout()
    await router.replace({ name: 'login' })
  } finally {
    loggingOut.value = false
    accountMenuOpen.value = false
  }
}

function closeAccountMenu(restoreFocus = false) {
  accountMenuOpen.value = false
  if (restoreFocus) nextTick(() => accountMenuTrigger.value?.focus())
}

function toggleAccountMenu(event) {
  accountMenuOpen.value = !accountMenuOpen.value
  if (accountMenuOpen.value && event.detail === 0) nextTick(() => accountLogoutButton.value?.focus())
}

function onSessionPointerdown(event) {
  if (accountMenuOpen.value && !accountMenuRoot.value?.contains(event.target)) closeAccountMenu()
}

function onSessionKeydown(event) {
  if (event.key === 'Escape' && accountMenuOpen.value) {
    closeAccountMenu(accountMenuRoot.value?.contains(document.activeElement))
  }
}

watch(() => [route.fullPath, business.value, showAdminChrome.value], () => closeAccountMenu())
function refreshVisiblePage() {
  if (!document.hidden && showAdminChrome.value) void store.refreshActiveNavigation({ revalidateAll: true }).catch(() => {})
}
onMounted(() => {
  document.addEventListener('pointerdown', onSessionPointerdown, true)
  document.addEventListener('keydown', onSessionKeydown)
  document.addEventListener('visibilitychange', refreshVisiblePage)
  window.addEventListener('focus', refreshVisiblePage)
})
onBeforeUnmount(() => {
  presence.stop()
  document.removeEventListener('pointerdown', onSessionPointerdown, true)
  document.removeEventListener('keydown', onSessionKeydown)
  document.removeEventListener('visibilitychange', refreshVisiblePage)
  window.removeEventListener('focus', refreshVisiblePage)
})
</script>

<style>
*, *::before, *::after { margin:0; padding:0; box-sizing:border-box; }
html {
  min-height: 100%;
  scrollbar-gutter: stable;
  background-color: var(--bg);
}
:root {
  color-scheme: light;
  --ink: #172033;
  --muted: #667085;
  --subtle: #8a94a6;
  --bg: #f6f9fc;
  --card: rgba(255,255,255,.88);
  --solid-card: #fff;
  --border: #dbe5f0;
  --line-soft: #edf2f7;
  --blue: #2457d6;
  --teal: #0f9f9a;
  --cyan: #2bbbd8;
  --violet: #7057e8;
  --danger: #a94675;
  --t1: var(--ink);
  --t2: var(--muted);
  --t3: var(--subtle);
  --accent: var(--blue);
  --accent-light: var(--soft-blue);
  --ok: var(--teal);
  --err: var(--danger);
  --soft-blue: #eef5ff;
  --soft-violet: #f2f0ff;
  --soft-teal: #eaf9f8;
  --r: 14px;
  --panel-r: 22px;
  --shadow: 0 20px 54px rgba(32, 54, 86, .12);
  --transition: .18s cubic-bezier(.4,0,.2,1);
}
body {
  min-height: 100dvh;
  font-family: var(--font-ui);
  background:
    radial-gradient(circle at 8% 0%, rgba(43,187,216,.18), transparent 32%),
    radial-gradient(circle at 94% 8%, rgba(112,87,232,.14), transparent 34%),
    var(--bg);
  background-repeat: no-repeat;
  background-attachment: fixed;
  color: var(--ink);
  line-height: 1.55;
  -webkit-font-smoothing: antialiased;
}
#app, .app { min-height: 100dvh; }
button, input, select, textarea { font: inherit; }
button { cursor: pointer; }
button:disabled { opacity: .45; cursor: not-allowed; }
a, button, input, select, textarea { transition: var(--transition); }
input[type="search"] { min-width: 0; }
input[type="search"]::placeholder { opacity: 1; text-overflow: clip; }
input[type="search"]::-webkit-search-cancel-button {
  width: 24px;
  height: 24px;
  margin: 0 0 0 4px;
  border-radius: 7px;
  background-color: transparent;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Cpath d='M4.25 4.25l7.5 7.5m0-7.5-7.5 7.5' fill='none' stroke='%23667085' stroke-width='1.6' stroke-linecap='round'/%3E%3C/svg%3E");
  background-position: center;
  background-repeat: no-repeat;
  background-size: 13px 13px;
  cursor: pointer;
  opacity: .78;
  -webkit-appearance: none;
  appearance: none;
}
input[type="search"]::-webkit-search-cancel-button:hover {
  background-color: var(--soft-blue);
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Cpath d='M4.25 4.25l7.5 7.5m0-7.5-7.5 7.5' fill='none' stroke='%232457d6' stroke-width='1.7' stroke-linecap='round'/%3E%3C/svg%3E");
  opacity: 1;
}
input[type="search"]:placeholder-shown::-webkit-search-cancel-button {
  width: 0;
  margin: 0;
  opacity: 0;
  pointer-events: none;
}
button:focus-visible, a:focus-visible, input:focus-visible, select:focus-visible, textarea:focus-visible {
  outline: 3px solid rgba(43,187,216,.28);
  outline-offset: 2px;
}
.admin-tabs {
  min-height: 64px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 9px 34px;
  border-bottom: 1px solid var(--border);
  background: rgba(255,255,255,.96);
  backdrop-filter: blur(16px);
  position: sticky;
  top: 0;
  z-index: 20;
}
.admin-brand { display: inline-flex; align-items: center; flex-shrink: 0; gap: 8px; color: var(--ink); text-decoration: none; font-size: 16px; font-weight: 500; white-space: nowrap; }
.admin-brand svg { width: 21px; height: 21px; color: var(--blue); fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.skip-link {
  position: fixed;
  z-index: 50;
  top: 8px;
  left: 10px;
  padding: 8px 12px;
  border-radius: 8px;
  background: var(--ink);
  color: #fff;
  text-decoration: none;
  transform: translateY(-150%);
}
.skip-link:focus { transform: translateY(0); }
.admin-nav { display: flex; align-items: center; justify-content: center; gap: 6px; flex: 1; min-width: 0; }
.admin-nav a {
  min-height: 44px;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 8px 14px;
  border-radius: 10px;
  color: var(--muted);
  text-decoration: none;
  font-size: 16px;
  font-weight: 400;
  white-space: nowrap;
  transition: color var(--transition), background-color var(--transition), box-shadow var(--transition);
}
.admin-nav a:hover { color: var(--ink); background: rgba(102,112,133,.06); }
.admin-nav a.active { color: var(--blue); background: var(--soft-blue); font-weight: 500; }
.admin-nav a:active { box-shadow: inset 0 1px 3px rgba(23,32,51,.06); }
.tab-icon { width: 17px; height: 17px; flex-shrink: 0; display: inline-flex; }
.tab-icon svg { width: 100%; height: 100%; }
.admin-session { position: relative; display: flex; align-items: center; flex-shrink: 0; gap: 8px; }
.session-connection { display: inline-flex; align-items: center; justify-content: center; min-width: 12px; }
.conn-dot { width: 7px; height: 7px; border-radius: 50%; }
.admin-session .connected .conn-dot { background: var(--teal); }
.admin-session .connecting .conn-dot { background: #b77910; }
.admin-session .disconnected .conn-dot,
.admin-session .idle .conn-dot { background: var(--subtle); }
.account-menu-trigger { display: inline-flex; align-items: center; justify-content: center; gap: 8px; min-height: 44px; padding: 5px 8px; border: 1px solid transparent; border-radius: 10px; background: transparent; color: var(--ink); font-size: 16px; font-weight: 400; }
.account-menu-trigger:hover,.account-menu-trigger.open { background: rgba(102,112,133,.05); border-color: var(--border); }
.session-avatar { display: grid; place-items: center; width: 30px; height: 30px; flex-shrink: 0; border: 1px solid var(--border); border-radius: 50%; color: var(--muted); background: var(--bg); font-size: 12px; font-weight: 400; }
.session-username { max-width: 112px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.session-chevron { width: 16px; height: 16px; fill: none; stroke: var(--muted); stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; transition: transform var(--transition); }
.account-menu-trigger.open .session-chevron { transform: rotate(180deg); }
.account-menu { position: absolute; top: calc(100% + 10px); right: 0; width: min(260px,calc(100vw - 24px)); padding: 8px; border: 1px solid var(--border); border-radius: 14px; background: var(--solid-card); box-shadow: 0 16px 40px rgba(23,32,51,.12); }
.account-menu-profile { display: flex; align-items: center; gap: 10px; padding: 10px; }
.account-menu-profile > span:last-child { min-width: 0; display: grid; gap: 3px; }
.account-menu-profile strong { overflow-wrap: anywhere; color: var(--ink); font-size: 16px; font-weight: 500; }
.account-menu-profile small { color: var(--muted); font-size: 12px; }
.account-menu-connection { display: flex; align-items: center; gap: 7px; padding: 8px 10px 14px; color: var(--muted); font-size: 12px; border-bottom: 1px solid var(--line-soft); margin-bottom: 6px; }
.logout-button {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-height: 44px;
  padding: 10px;
  border: 1px solid transparent;
  border-radius: 9px;
  background: #fff;
  color: var(--muted);
  font-size: 14px;
  font-weight: 400;
}
.logout-button svg { width: 17px; height: 17px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.logout-button:hover:not(:disabled) { color: var(--danger); background: rgba(169,70,117,.05); }
.session-menu-enter-active,.session-menu-leave-active { transition: opacity .15s ease, transform .15s ease; }
.session-menu-enter-from,.session-menu-leave-to { opacity: 0; transform: translateY(-6px); }
.admin-content { width: min(1420px, calc(100% - 48px)); min-height: calc(100dvh - 64px); position: relative; margin: 0 auto; padding: 16px 0 46px; }
.admin-content.console-admin-content { width: min(1420px, calc(100% - 48px)); padding: 16px 0 46px; }
.standalone-content { min-height: 100dvh; }
.eyebrow {
  margin: 0 0 5px;
  color: var(--blue);
  font-size: 12px;
  font-weight: var(--font-semibold);
  letter-spacing: .08em;
  text-transform: uppercase;
}
.panel h2 { color: var(--ink); }
.panel p, .tip { color: var(--muted); }
.card {
  background: var(--card);
  border: 1px solid rgba(255,255,255,.7);
  border-radius: var(--panel-r);
  box-shadow: var(--shadow);
  padding: 20px;
  margin-bottom: 16px;
  backdrop-filter: blur(16px);
}
.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 16px;
  color: var(--ink);
}
.panel-head h2 { margin: 0; font-size: 18px; line-height: 1.35; }
.btn {
  min-width: 84px;
  min-height: 40px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 8px 12px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--solid-card);
  color: var(--ink);
  font-size: 14px;
  text-decoration: none;
  font-weight: var(--font-medium);
}
.btn:hover { border-color: rgba(36,87,214,.42); }
.btn:active { transform: scale(.97); }
.btn-dark, .btn.primary {
  color: white;
  border-color: transparent;
  background: linear-gradient(135deg, var(--blue), var(--violet));
}
.btn.small { min-width: 64px; min-height: 34px; padding: 6px 10px; font-size: 13px; }
.btn-danger { color: var(--danger); background: rgba(169,70,117,.08); border-color: rgba(169,70,117,.18); }
.tag {
  display: inline-flex;
  align-items: center;
  min-height: 28px;
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: var(--font-medium);
  white-space: nowrap;
  border: 0;
}
.tag-ok { color: var(--teal); background: rgba(15,159,154,.11); }
.tag-running { color: var(--blue); background: rgba(36,87,214,.11); }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th { text-align: left; padding: 10px 12px; color: var(--muted); font-weight: var(--font-medium); border-bottom: 1px solid var(--border); font-size: 12px; background: #edf5ff; }
td { padding: 10px 12px; border-bottom: 1px solid var(--line-soft); }
tr:hover td { background: rgba(238,245,255,.6); }
.tip { font-size: 13px; margin-top: 4px; line-height: 1.5; }
.empty { color: var(--subtle); text-align: center; padding: 36px 20px; font-size: 14px; }
.row { display: flex; gap: 14px; }
.row > * { flex: 1; }
@media (max-width: 800px) { .row { flex-direction: column; } }
.select, input, select, textarea {
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--solid-card);
  color: var(--ink);
}
.actions, .row-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  flex-wrap: wrap;
}
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { transition: none !important; animation: none !important; }
}
@media (max-width: 1180px) {
  .admin-tabs { padding-inline: 18px; gap: 12px; }
  .admin-nav { gap: 4px; }
  .admin-nav a { padding-inline: 10px; }
  .session-username { max-width: 88px; }
}
@media (max-width: 980px) {
  .admin-tabs { display: grid; grid-template-columns: 1fr auto; gap: 8px; padding-block: 8px; }
  .admin-nav { grid-column: 1 / -1; grid-row: 2; justify-content: space-between; }
  .admin-nav a { flex: 1; justify-content: center; }
  .admin-session { justify-self: end; }
}
@media (max-width: 760px) {
  .admin-tabs { padding-inline: 12px; }
  .admin-content { width: min(100% - 24px, 1420px); }
  .admin-content.console-admin-content { width: min(100% - 24px, 1420px); padding-top: 16px; }
  .panel-head { flex-direction: column; align-items: stretch; }
}
@media (max-width: 600px) {
  .admin-nav { display: grid; grid-template-columns: repeat(5,minmax(0,1fr)); gap: 4px; }
  .admin-nav a { flex-direction: column; gap: 4px; min-height: 56px; padding: 6px 2px; font-size: 13px; }
  .admin-brand { font-size: 15px; }
  .admin-session { gap: 4px; }
  .account-menu-trigger { gap: 6px; font-size: 14px; padding-inline: 6px; }
  .session-username { max-width: 100px; }
}
</style>
