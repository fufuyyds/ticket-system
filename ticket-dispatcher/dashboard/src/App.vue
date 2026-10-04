<template>
  <div class="app">
    <a v-if="showAdminChrome" class="skip-link" href="#main-content">跳到主要内容</a>
    <header v-if="showAdminChrome" class="admin-tabs">
      <nav class="admin-nav" aria-label="管理端导航">
        <router-link v-for="t in tabs" :key="t.to" :to="t.to" :class="{active: isActive(t.to)}">
          <span class="tab-icon" v-html="t.icon"></span>
          {{ t.label }}
        </router-link>
      </nav>
      <div class="admin-session">
        <span class="session-user">
          <b>{{ auth.state.user?.username }}</b>
          <small>{{ auth.isViewingAsLevelOne.value ? '一级代理视角' : (auth.state.user?.role === 'super_admin' ? '超级管理员' : (Number(auth.state.user?.agent_level || 1) === 2 ? '二级代理' : '一级代理')) }}</small>
        </span>
        <span class="conn" :class="connectionState">
          <span class="conn-dot"></span>
          {{ connectionLabel }}
        </span>
        <button class="logout-button" type="button" @click="logout">退出</button>
      </div>
    </header>

    <main id="main-content" :class="mainClass" tabindex="-1">
      <div v-if="showAdminChrome" class="business-switch-dock"><BusinessSwitch /></div>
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
import { computed, defineAsyncComponent, onBeforeUnmount, watch, watchEffect } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { createAdminPresence } from './adminPresence.js'
import { useSchedulerStore } from './stores/scheduler'
import { takeWsTicket, useAdminAuth } from './auth'
import { api } from './api'
import UiConfirmDialog from './components/UiConfirmDialog.vue'
import BusinessSwitch from './components/BusinessSwitch.vue'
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
    { to: '/', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><rect x="4" y="5" width="16" height="11" rx="2"/><path d="M9 20h6M12 16v4"/></svg>', label: '控制台' },
    { to: '/accounts', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M20 21a8 8 0 0 0-16 0"/><circle cx="12" cy="7" r="4"/></svg>', label: '账号管理' },
    { to: '/audit', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M5 20V10M12 20V4M19 20v-7"/></svg>', label: '审计记录' },
    { to: '/revenue', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M6 4h12M6 20h12M8 8l4 4 4-4M12 12v8"/></svg>', label: '收益中心' },
    { to: '/management', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M19 8v6M16 11h6"/></svg>', label: '管理系统' },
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

watchEffect(() => {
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
    })
  } else {
    presence.stop({ notify: false })
    presenceUserId = ''
    activeSessionScope = ''
    activeBusiness = ''
    store.stop()
  }
})

watch(
  () => [route.name, auth.state.ready, auth.authenticated.value, business.value],
  () => {
    if (!auth.state.ready || !auth.authenticated.value || business.value === 'cpp') {
      store.setActiveNavigationParts([])
      return
    }
    const parts = route.meta.navigationParts || []
    store.setActiveNavigationParts(parts)
    void store.warmNavigation({
      superAdmin: auth.isSuperAdmin.value,
      teamAccess: auth.canViewTeam.value,
      routeName: String(route.name || 'console'),
    }).then(() => store.ensureNavigationParts(parts)).catch(() => {})
  },
  { immediate: true },
)

async function logout() {
  presence.stop()
  presenceUserId = ''
  store.stop()
  await api.authLogout()
  await router.replace({ name: 'login' })
}

onBeforeUnmount(() => presence.stop())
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
  font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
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
  margin: 0 0 0 7px;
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
button:focus-visible, a:focus-visible, input:focus-visible, select:focus-visible, textarea:focus-visible {
  outline: 3px solid rgba(43,187,216,.28);
  outline-offset: 2px;
}
.admin-tabs {
  height: 58px;
  display: flex;
  align-items: stretch;
  justify-content: space-between;
  gap: 16px;
  padding: 0 34px;
  border-bottom: 1px solid var(--border);
  background: rgba(255,255,255,.78);
  backdrop-filter: blur(16px);
  position: sticky;
  top: 0;
  z-index: 20;
}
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
.admin-nav { display: flex; align-items: stretch; gap: 8px; }
.admin-nav a {
  position: relative;
  min-width: 132px;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 0 18px;
  color: var(--subtle);
  text-decoration: none;
  font-size: 16px;
  font-weight: 650;
}
.admin-nav a:hover { color: var(--ink); }
.admin-nav a.active { color: var(--ink); }
.admin-nav a.active::after {
  content: "";
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 3px;
  border-radius: 999px 999px 0 0;
  background: var(--ink);
}
.tab-icon { width: 19px; height: 19px; display: inline-flex; }
.tab-icon svg { width: 100%; height: 100%; }
.admin-session { display: flex; align-items: center; gap: 10px; }
.session-user { display: grid; padding-right: 10px; border-right: 1px solid var(--border); line-height: 1.2; }
.session-user b { color: var(--ink); font-size: 12px; }
.session-user small { margin-top: 2px; color: var(--subtle); font-size: 10px; }
.conn { display: inline-flex; align-items: center; gap: 6px; color: var(--muted); font-size: 13px; }
.conn-dot { width: 7px; height: 7px; border-radius: 50%; }
.conn.connected .conn-dot { background: var(--teal); box-shadow: 0 0 8px rgba(15,159,154,.35); }
.conn.connecting .conn-dot { background: #d28a13; box-shadow: 0 0 8px rgba(210,138,19,.28); }
.conn.disconnected .conn-dot,
.conn.idle .conn-dot { background: var(--subtle); }
.logout-button {
  min-height: 34px;
  padding: 5px 10px;
  border: 1px solid var(--border);
  border-radius: 9px;
  background: #fff;
  color: var(--muted);
  font-size: 12px;
}
.logout-button:hover { color: var(--danger); border-color: rgba(169,70,117,.25); }
.admin-content { width: min(1420px, calc(100% - 48px)); min-height: calc(100dvh - 58px); position: relative; margin: 0 auto; padding: 26px 0 46px; }
.admin-content.console-admin-content { width: min(1420px, calc(100% - 48px)); padding: 26px 0 46px; }
.standalone-content { min-height: 100dvh; }
.business-switch-dock { position: absolute; z-index: 12; top: 45px; left: 50%; display: flex; justify-content: center; transform: translateX(-50%); }
.page-title .business-switch { display: none; }
.page-title {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 18px;
  margin-bottom: 18px;
}
.eyebrow {
  margin: 0 0 5px;
  color: var(--blue);
  font-size: 12px;
  font-weight: 800;
  letter-spacing: .08em;
  text-transform: uppercase;
}
.page-title h1, .panel h2, .glass-panel h2 { color: var(--ink); }
.page-title h1 { margin-bottom: 4px; font-size: 32px; line-height: 1.15; }
.page-title p, .panel p, .tip { color: var(--muted); }
.page-title.section-page-title > div > .eyebrow {
  color: var(--muted);
  font-size: 12px;
}
.page-title.section-page-title .title-line > h1 {
  color: var(--ink);
  font-size: 30px;
}
.card {
  background: var(--card);
  border: 1px solid rgba(255,255,255,.7);
  border-radius: var(--panel-r);
  box-shadow: var(--shadow);
  padding: 20px;
  margin-bottom: 16px;
  backdrop-filter: blur(16px);
}
.card-head, .panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 16px;
  color: var(--ink);
}
.card-head { font-size: 18px; font-weight: 760; }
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
}
.btn:hover { border-color: rgba(36,87,214,.42); }
.btn:active { transform: scale(.97); }
.btn-dark, .btn.primary {
  color: white;
  border-color: transparent;
  background: linear-gradient(135deg, var(--blue), var(--violet));
}
.btn.ghost { background: transparent; }
.btn.small { min-width: 64px; min-height: 34px; padding: 6px 10px; font-size: 13px; }
.btn-danger, .soft-danger { color: var(--danger); background: rgba(169,70,117,.08); border-color: rgba(169,70,117,.18); }
.tag {
  display: inline-flex;
  align-items: center;
  min-height: 28px;
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 760;
  white-space: nowrap;
  border: 0;
}
.tag-idle, .tag-valid, .tag-ok { color: var(--teal); background: rgba(15,159,154,.11); }
.tag-busy, .tag-running { color: var(--blue); background: rgba(36,87,214,.11); }
.tag-paused, .tag-stopped, .tag-vip { color: var(--violet); background: rgba(112,87,232,.12); }
.tag-offline, .tag-ended { color: #596579; background: rgba(107,114,128,.14); }
.bar { height: 4px; background: var(--border); border-radius: 2px; overflow: hidden; }
.bar-fill { height: 100%; background: var(--blue); border-radius: 2px; transition: width .5s cubic-bezier(.4,0,.2,1); }
table { width: 100%; border-collapse: collapse; font-size: .82em; }
th { text-align: left; padding: 10px 12px; color: var(--muted); font-weight: 760; border-bottom: 1px solid var(--border); font-size: 12px; background: #edf5ff; }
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
.modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(23,32,51,.42);
  display: flex;
  align-items: flex-start;
  justify-content: center;
  z-index: 50;
  overflow-y: auto;
  padding: 40px 16px;
}
.modal {
  width: min(640px, 100%);
  border: 1px solid rgba(255,255,255,.72);
  border-radius: 22px;
  background: rgba(255,255,255,.94);
  box-shadow: 0 24px 80px rgba(23,32,51,.24);
  padding: 20px;
  backdrop-filter: blur(18px);
}
.modal-wide { width: min(920px, calc(100% - 24px)); }
.actions, .title-actions, .row-actions {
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
  .admin-tabs { padding-inline: 18px; gap: 8px; }
  .admin-nav { gap: 2px; }
  .admin-nav a { min-width: 116px; padding-inline: 11px; font-size: 15px; }
  .session-user { display: none; }
}
@media (max-width: 920px) {
  .admin-tabs { overflow-x: auto; }
  .admin-session { display: none; }
}
@media (max-width: 760px) {
  .admin-tabs { padding: 0 12px; gap: 8px; overflow-x: auto; }
  .admin-nav a { min-width: 118px; padding: 0 12px; font-size: 15px; }
  .admin-session { display: none; }
  .admin-content { width: min(100% - 24px, 1420px); }
  .admin-content.console-admin-content { width: min(100% - 24px, 1420px); padding-top: 16px; }
  .business-switch-dock { position: relative; top: auto; left: auto; margin: 0 0 14px; transform: none; }
  .page-title, .card-head, .panel-head { flex-direction: column; align-items: stretch; }
}
</style>
