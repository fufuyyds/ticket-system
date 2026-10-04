import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')

test('普通管理员可进入设置中心但看不到抢票参数', () => {
  const router = readFileSync(resolve(dashboardRoot, 'src/router.js'), 'utf8')
  const consolePage = readFileSync(
    resolve(dashboardRoot, 'src/components/WorkerConsole.vue'),
    'utf8',
  )

  assert.match(router, /path: '\/settings'.*requiresAuth: true/)
  assert.doesNotMatch(router, /path: '\/settings'.*superAdmin: true/)
  assert.match(consolePage, /<router-link to="\/settings"/)
  assert.match(consolePage, /<article v-if="isSuperAdmin" class="card original-module settings-card">/)
  assert.match(consolePage, /<h2>推送<\/h2>/)
  assert.doesNotMatch(consolePage, /<h2>BHYG 推送<\/h2>/)
})
