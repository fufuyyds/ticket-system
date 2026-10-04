import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const component = readFileSync(
  resolve(import.meta.dirname, '../src/components/CppPublicPortal.vue'),
  'utf8',
)

test('CPP 授权成功后使用接口签发的 authorization_token 解锁登录区', () => {
  const verifyFlow = component
    .split('\n')
    .find(line => line.startsWith('async function verifyAuthorization()')) || ''

  assert.match(verifyFlow, /result\.authorization_token/)
  assert.doesNotMatch(verifyFlow, /authorizationToken\.value = result\.token/)
})

test('CPP 刷新后不恢复上一次授权状态', () => {
  assert.doesNotMatch(component, /sessionStorage\.setItem\('cppAuthorizationToken'/)
  assert.doesNotMatch(component, /sessionStorage\.getItem\('cppAuthorizationToken'/)
})

test('CPP 授权解锁登录区时不会触发账号字段自动填充', () => {
  assert.match(component, /<form v-if="loginMethod === 'sms'"[^>]*autocomplete="off"/)
  assert.match(component, /<form v-else[^>]*autocomplete="off"/)
  assert.match(component, /name="cpp-account-phone"[^>]*autocomplete="off"/)
  assert.match(component, /name="cpp-account-password"[^>]*autocomplete="new-password"/)
  assert.match(component, /function clearLoginFields\(\)[\s\S]*phone\.value = ''[\s\S]*password\.value = ''[\s\S]*smsCode\.value = ''/)
  assert.match(component, /verifyAuthorization\(\)[\s\S]*clearLoginFields\(\)[\s\S]*authorizationToken\.value = result\.authorization_token/)
})
