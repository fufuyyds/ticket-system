import assert from 'node:assert/strict'
import { test } from 'node:test'

import { navigationFirstParts } from '../src/navigationPrefetch.js'

test('各入口只把当前首屏真正需要的实时数据放进高优先级请求', () => {
  assert.deepEqual(navigationFirstParts('console', true), ['core', 'instances'])
  assert.deepEqual(navigationFirstParts('console-instances', true), ['core', 'instances', 'adminUsers'])
  assert.deepEqual(navigationFirstParts('console-settings', true), ['core', 'settings'])
  assert.deepEqual(navigationFirstParts('accounts', true), ['core', 'adminUsers'])
  assert.deepEqual(navigationFirstParts('audit', true), ['audit'])
  assert.deepEqual(navigationFirstParts('revenue', true), ['revenue'])
  assert.deepEqual(navigationFirstParts('management', true), ['management'])
  assert.deepEqual(navigationFirstParts('accounts', false), ['core'])
  assert.deepEqual(navigationFirstParts('management', false), ['management'])
})
