import assert from 'node:assert/strict'
import { test } from 'node:test'

import { scrollOptionIntoView } from '../src/selectScrollPosition.js'

test('带搜索框的下拉打开时仍把已选项完整放在列表顶部', () => {
  const options = {
    scrollTop: 120,
    getBoundingClientRect: () => ({ top: 200 }),
  }
  const selected = {
    // 选项和列表之间还隔着搜索框；两者不共享 offsetTop 原点。
    offsetTop: 248,
    getBoundingClientRect: () => ({ top: 248 }),
  }

  scrollOptionIntoView(options, selected, 'start')

  assert.equal(options.scrollTop, 168)
})

test('键盘移动只滚动下拉列表，不调用可能带动页面的 scrollIntoView', () => {
  const options = {
    scrollTop: 80,
    getBoundingClientRect: () => ({ top: 200, bottom: 480 }),
  }
  const selected = {
    getBoundingClientRect: () => ({ top: 470, bottom: 520 }),
  }

  scrollOptionIntoView(options, selected)

  assert.equal(options.scrollTop, 120)
})
