import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const component = readFileSync(resolve(dashboardRoot, 'src/components/PublicBilibiliPortal.vue'), 'utf8')

test('B站用户端浏览器刷新清除本地令牌并回到登录页，普通挂载仍可恢复会话', () => {
  const applyLogin = component.match(/function applyPublicLogin\(result\) \{[\s\S]*?\n\}/)?.[0] || ''
  const restoreLogin = component.match(/async function restorePublicLogin\(\) \{[\s\S]*?\n\}/)?.[0] || ''
  const mounted = component.match(/onMounted\(\(\) => \{[\s\S]*?\n\}\)/)?.[0] || ''

  assert.match(applyLogin, /sessionStorage\.setItem\('bilibiliPublicSessionToken', result\.token\)/)
  assert.match(restoreLogin, /sessionStorage\.getItem\('bilibiliPublicSessionToken'\)/)
  assert.match(restoreLogin, /token\.value = savedToken[\s\S]*?await api\.publicBilibiliAccountStatus\(savedToken\)/)
  assert.match(restoreLogin, /api\.publicBilibiliAccountStatus\(savedToken\)/)
  assert.match(restoreLogin, /api\.publicBuyerList\(savedToken\)/)
  assert.match(restoreLogin, /sessionStorage\.removeItem\('bilibiliPublicSessionToken'\)/)
  assert.match(component, /function isBrowserRefresh\(\)[\s\S]*?navigation\?\.type === 'reload'/)
  assert.match(mounted, /if \(isBrowserRefresh\(\)\) clearPublicSession\(\)\s*else restorePublicLogin\(\)/)
})
