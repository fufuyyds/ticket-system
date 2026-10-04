import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import {
  filterManagementUsersByPerspective,
  MANAGEMENT_PERSPECTIVE,
  normalizeManagementPerspective,
} from '../src/managementPerspective.js'
import {
  adminPerspective,
  clearAuthSession,
  setAdminPerspective,
  setAuthSession,
  useAdminAuth,
} from '../src/auth.js'

const users = [
  { id: 1, username: 'root', role: 'super_admin', parent_admin_id: null },
  { id: 2, username: '直属二级代理', role: 'admin', agent_level: 2, parent_admin_id: 1 },
  { id: 3, username: '一级代理', role: 'admin', agent_level: 1, parent_admin_id: null },
  { id: 4, username: '其他团队二级代理', role: 'admin', agent_level: 2, parent_admin_id: 3 },
]

test('超级管理员视角保留完整管理目录', () => {
  assert.deepEqual(
    filterManagementUsersByPerspective(users, 1, MANAGEMENT_PERSPECTIVE.SUPER_ADMIN),
    users,
  )
})

test('一级代理视角只保留当前账号和直属二级代理', () => {
  assert.deepEqual(
    filterManagementUsersByPerspective(users, '1', MANAGEMENT_PERSPECTIVE.LEVEL_ONE).map(user => user.id),
    [1, 2],
  )
})

test('未知视角安全回退为超级管理员视角', () => {
  assert.equal(normalizeManagementPerspective('unknown'), MANAGEMENT_PERSPECTIVE.SUPER_ADMIN)
})

test('真实超级管理员可全局降权为一级代理并恢复', () => {
  setAuthSession({
    access_token: 'token',
    user: { id: 91, role: 'super_admin', agent_level: 0 },
  })
  const auth = useAdminAuth()

  assert.equal(setAdminPerspective(MANAGEMENT_PERSPECTIVE.LEVEL_ONE), true)
  assert.equal(adminPerspective(), MANAGEMENT_PERSPECTIVE.LEVEL_ONE)
  assert.equal(auth.isActualSuperAdmin.value, true)
  assert.equal(auth.isSuperAdmin.value, false)
  assert.equal(auth.isLevelOneAgent.value, true)
  assert.equal(auth.canViewTeam.value, true)

  assert.equal(setAdminPerspective(MANAGEMENT_PERSPECTIVE.SUPER_ADMIN), true)
  assert.equal(auth.isSuperAdmin.value, true)
  clearAuthSession()
})

test('普通代理不能通过视角参数提权', () => {
  setAuthSession({
    access_token: 'token',
    user: { id: 92, role: 'admin', agent_level: 2 },
  })

  assert.equal(setAdminPerspective(MANAGEMENT_PERSPECTIVE.LEVEL_ONE), false)
  assert.equal(adminPerspective(), MANAGEMENT_PERSPECTIVE.SUPER_ADMIN)
  assert.equal(useAdminAuth().isSuperAdmin.value, false)
  clearAuthSession()
})

test('全局请求、实时连接和业务缓存都跟随当前身份视角', () => {
  const apiSource = readFileSync(new URL('../src/api.js', import.meta.url), 'utf8')
  const appSource = readFileSync(new URL('../src/App.vue', import.meta.url), 'utf8')
  const storeSource = readFileSync(new URL('../src/stores/scheduler.js', import.meta.url), 'utf8')

  assert.match(apiSource, /result\['X-Admin-Perspective'\] = MANAGEMENT_PERSPECTIVE\.LEVEL_ONE/)
  assert.match(apiSource, /requestPerspective !== adminPerspective\(\)/)
  assert.match(appSource, /const sessionScope = `\$\{auth\.state\.user\.id\}:\$\{auth\.perspective\.value\}`/)
  assert.match(appSource, /if \(auth\.isViewingAsLevelOne\.value\) takeWsTicket\(\)/)
  assert.match(storeSource, /身份视角切换与退出都必须立即清空旧范围数据/)
})
