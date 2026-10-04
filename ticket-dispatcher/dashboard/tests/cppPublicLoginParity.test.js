import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const root = resolve(import.meta.dirname, '..')
const component = readFileSync(resolve(root, 'src/components/CppPublicPortal.vue'), 'utf8')
const css = readFileSync(resolve(root, 'src/cpp.css'), 'utf8')

test('CPP 登录页品牌区与 B 站一致，不显示未登录小字', () => {
  const topbar = component.match(/<header class="topbar">[\s\S]*?<\/header>/)?.[0] || ''

  assert.match(topbar, /<b>CPP抢票申请<\/b>/)
  assert.doesNotMatch(topbar, /<span v-else>/)
  assert.doesNotMatch(topbar, /cppticket 1\.0\.9|ALLCPP 平台登录/)
})

test('CPP 登录页使用 B 站相同的画布位置、控件尺寸和字号', () => {
  assert.match(css, /html\{[^}]*scrollbar-gutter:stable/)
  assert.match(css, /\.shell\{width:min\(100%,520px\);margin:0 auto;padding:14px 12px 38px\}/)
  assert.match(css, /\.login-only \.shell\{[^}]*padding-top:clamp\(18px,6vh,72px\)/)
  assert.match(css, /\.login-panel\{padding:18px;border-radius:24px\}/)
  assert.match(css, /\.login-title h1\{font-size:26px\}/)
  assert.match(css, /\.authorization-form\{width:min\(100%,380px\)/)
  assert.match(css, /\.field\{[^}]*margin-bottom:10px[^}]*font-size:13px/)
  assert.doesNotMatch(css, /\.authorization-field,\.sms-field\{margin:0\}/)
  assert.match(css, /\.brand-mark\{font-size:15px\}/)
  assert.match(css, /\.input,input\{[^}]*height:44px/)
  assert.match(css, /\.btn\{[^}]*min-height:44px[^}]*font-size:14px/)
})

test('CPP 验证与短信验证码控件使用 B 站最终渲染规则', () => {
  const authorizationRule = css.match(/\.authorization-verify\{[^}]*\}/)?.[0] || ''
  const mobileRule = css.match(/@media\(max-width:420px\)\{[^\n]*/)?.[0] || ''
  const smsButtonText = component
    .split('\n')
    .find(line => line.includes('const smsButtonText = computed')) || ''

  assert.doesNotMatch(authorizationRule, /!important/)
  assert.match(css, /\.sms-code-line\{grid-template-columns:minmax\(0,1fr\) auto\}/)
  assert.doesNotMatch(mobileRule, /\.authorization-line|\.authorization-verify/)
  assert.match(smsButtonText, /'发送验证码'/)
  assert.doesNotMatch(smsButtonText, /'获取验证码'/)
})
