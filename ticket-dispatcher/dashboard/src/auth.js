import { computed, reactive } from 'vue'
import {
  MANAGEMENT_PERSPECTIVE,
  normalizeManagementPerspective,
} from './managementPerspective.js'

const state = reactive({
  accessToken: '',
  user: null,
  wsTicket: '',
  managementPerspective: MANAGEMENT_PERSPECTIVE.SUPER_ADMIN,
  ready: false,
})

function perspectiveStorageKey(userId) {
  return `ticket-dispatcher:admin-perspective:${String(userId || 'anonymous')}`
}

function storedPerspective(user) {
  if (user?.role !== 'super_admin') return MANAGEMENT_PERSPECTIVE.SUPER_ADMIN
  try {
    return normalizeManagementPerspective(
      globalThis.sessionStorage?.getItem(perspectiveStorageKey(user.id)),
    )
  } catch {
    return MANAGEMENT_PERSPECTIVE.SUPER_ADMIN
  }
}

export function setAuthSession(payload) {
  const previousUserId = state.user?.id
  state.accessToken = payload?.access_token || ''
  state.user = payload?.user || null
  state.wsTicket = payload?.ws_ticket || ''
  if (String(previousUserId ?? '') !== String(state.user?.id ?? '')) {
    state.managementPerspective = storedPerspective(state.user)
  } else if (state.user?.role !== 'super_admin') {
    state.managementPerspective = MANAGEMENT_PERSPECTIVE.SUPER_ADMIN
  }
  state.ready = true
}

export function takeWsTicket() {
  const ticket = state.wsTicket
  state.wsTicket = ''
  return ticket
}

export function clearAuthSession() {
  state.accessToken = ''
  state.user = null
  state.wsTicket = ''
  state.managementPerspective = MANAGEMENT_PERSPECTIVE.SUPER_ADMIN
  state.ready = true
}

export function markAuthPending() {
  state.ready = false
}

export function accessToken() {
  return state.accessToken
}

export function adminPerspective() {
  if (state.user?.role !== 'super_admin') return MANAGEMENT_PERSPECTIVE.SUPER_ADMIN
  return normalizeManagementPerspective(state.managementPerspective)
}

export function setAdminPerspective(perspective) {
  if (state.user?.role !== 'super_admin') return false
  const normalized = normalizeManagementPerspective(perspective)
  state.managementPerspective = normalized
  try {
    globalThis.sessionStorage?.setItem(perspectiveStorageKey(state.user.id), normalized)
  } catch {
    // 浏览器禁用会话存储时，当前页面中的降权视角仍然有效。
  }
  return true
}

export function useAdminAuth() {
  const isActualSuperAdmin = computed(() => state.user?.role === 'super_admin')
  const isViewingAsLevelOne = computed(() => (
    isActualSuperAdmin.value
    && adminPerspective() === MANAGEMENT_PERSPECTIVE.LEVEL_ONE
  ))
  return {
    state,
    authenticated: computed(() => Boolean(state.accessToken && state.user)),
    isActualSuperAdmin,
    isViewingAsLevelOne,
    perspective: computed(() => adminPerspective()),
    setPerspective: setAdminPerspective,
    isSuperAdmin: computed(() => isActualSuperAdmin.value && !isViewingAsLevelOne.value),
    isLevelOneAgent: computed(() => isViewingAsLevelOne.value || (state.user?.role === 'admin' && Number(state.user?.agent_level || 1) === 1)),
    isLevelTwoAgent: computed(() => state.user?.role === 'admin' && Number(state.user?.agent_level || 1) === 2),
    canViewTeam: computed(() => (
      (isActualSuperAdmin.value && !isViewingAsLevelOne.value)
      || isViewingAsLevelOne.value
      || (state.user?.role === 'admin' && Number(state.user?.agent_level || 1) === 1)
    )),
  }
}
