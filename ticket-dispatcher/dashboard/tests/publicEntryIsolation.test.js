import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')

test('独立公共入口不得依赖未安装的管理端路由器', () => {
  const component = readFileSync(
    resolve(dashboardRoot, 'src/components/PublicBilibiliPortal.vue'),
    'utf8',
  )

  assert.doesNotMatch(component, /from ['"]vue-router['"]/)
  assert.doesNotMatch(component, /\buseRoute\s*\(/)
  assert.match(component, /new URLSearchParams\(window\.location\.search\)/)
})

test('B站账号手机号只显示登录账号手机号，不得冒用购买人或抢票配置手机号', () => {
  const component = readFileSync(
    resolve(dashboardRoot, 'src/components/PublicBilibiliPortal.vue'),
    'utf8',
  )

  const accountPhoneBlock = component.match(/const accountPhone = computed\(\(\) => \{[\s\S]*?\n\}\)/)?.[0] || ''
  assert.match(accountPhoneBlock, /account\.value\?\.phone/)
  assert.match(accountPhoneBlock, /未绑定手机号/)
  assert.match(accountPhoneBlock, /获取中…/)
  assert.match(accountPhoneBlock, /暂未获取/)
  assert.doesNotMatch(accountPhoneBlock, /primarySubmitPhone|buyers/)
  assert.match(component, /publicQrPoll\(qrKey\.value, authorizationToken\.value\)/)
  assert.match(component, /publicBilibiliAccountStatus\(token\.value\)/)
  assert.match(component, /aria-live="polite"/)

  const qrPanelBeforeCode = component.split('id="qr-login-panel"')[1]?.split('<div class="qr qr-large"')[0] || ''
  assert.doesNotMatch(qrPanelBeforeCode, /B站绑定手机号|v-model="smsPhone"|type="tel"/)
})

test('抢票配置查询输入框保留B站登录账号手机号语义', () => {
  const component = readFileSync(
    resolve(dashboardRoot, 'src/components/PublicBilibiliPortal.vue'),
    'utf8',
  )

  assert.doesNotMatch(component, /输入 B 站登录账号绑定手机号，查看或更新已提交配置/)
  assert.match(component, /aria-label="B站登录账号绑定手机号"/)
  assert.match(component, /placeholder="输入B站绑定手机号"/)
  assert.match(component, /\.lookup-search-line \{ margin-top: 10px; \}/)
  assert.match(component, /publicQueryTasks\(lookupPhone\.value\.trim\(\), lookupToken\)/)
  assert.match(component, /查询我的配置/)
  assert.doesNotMatch(component, /publicQueryTasks\(lookupPhone\.value\.trim\(\), authorizationToken\.value\)/)
  assert.doesNotMatch(component, /输入提交时的手机号/)
})

test('公共登录页使用紧凑且稳定的登录方式布局，并锁定移动端缩放', () => {
  const component = readFileSync(
    resolve(dashboardRoot, 'src/components/PublicBilibiliPortal.vue'),
    'utf8',
  )
  const publicHtml = readFileSync(resolve(dashboardRoot, 'public.html'), 'utf8')
  const publicCss = readFileSync(resolve(dashboardRoot, 'src/public.css'), 'utf8')

  assert.doesNotMatch(component, /手机号验证码登录/)
  assert.doesNotMatch(component, /smsLoggingIn \? '登录中\.\.\.' : '登录 B站'/)
  assert.match(component, /smsLoggingIn \? '登录中\.\.\.' : '登录'/)
  assert.match(component, /<small v-if="smsPhoneError"/)
  assert.doesNotMatch(component, /\.login-body \{[\s\S]*?min-height: 410px;/)
  assert.match(component, /\.qr-large \{[\s\S]*?width: clamp\(176px, 52vw, 210px\);/)
  assert.match(component, /\.login-tabs \{[\s\S]*?width: min\(100%, 380px\);/)
  assert.match(component, /\.tab \{[\s\S]*?min-height: 44px;/)
  assert.match(component, /error\.status === 401/)
  assert.match(component, /authorizationError\.value = '授权码错误'/)
  assert.match(component, /authorizationError\.value = '服务繁忙，请稍后重试'/)
  assert.doesNotMatch(component, /authorizationError\.value = .*授权码错误或已停用/)
  assert.match(component, /<form class="authorization-form" novalidate/)
  assert.doesNotMatch(component, /authorizationCode\.length < 6 \|\| Boolean\(authorizationToken\)/)
  assert.match(component, /if \(authorizationCode\.value\.length < 6\) \{\s*authorizationError\.value = '授权码错误'/)
  assert.match(publicHtml, /maximum-scale=1\.0/)
  assert.match(publicHtml, /user-scalable=no/)
  assert.match(publicCss, /touch-action: pan-x pan-y;/)
  assert.match(publicCss, /scrollbar-gutter: stable;/)
})

test('公共入口隐藏技术错误码，并以退避轮询刷新任务', () => {
  const component = readFileSync(
    resolve(dashboardRoot, 'src/components/PublicBilibiliPortal.vue'),
    'utf8',
  )
  const publicApi = readFileSync(resolve(dashboardRoot, 'src/publicApi.js'), 'utf8')

  assert.doesNotMatch(publicApi, /response\.statusText/)
  assert.doesNotMatch(publicApi, /`\$\{response\.status\}/)
  assert.match(publicApi, /服务繁忙，请稍后重试/)
  assert.match(publicApi, /网络连接不稳定，请稍后重试/)
  assert.match(component, /PUBLIC_TASK_REFRESH_BASE_MS\s*=\s*15_000/)
  assert.match(component, /PUBLIC_TASK_REFRESH_MAX_MS\s*=\s*60_000/)
  assert.match(component, /setTimeout\(runPublicTaskRefresh/)
  assert.doesNotMatch(component, /publicTaskTimer\s*=\s*setInterval/)
})
