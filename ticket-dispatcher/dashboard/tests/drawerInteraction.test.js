import assert from 'node:assert/strict'
import { test } from 'node:test'

import { drawerSideFromTrigger, pointerIsOutsideDrawer } from '../src/drawerInteraction.js'

function triggerAt(left, width = 40) {
  return { getBoundingClientRect: () => ({ left, width }) }
}

test('抽屉始终显示在触发按钮所在侧的相反方向', () => {
  assert.equal(drawerSideFromTrigger(triggerAt(80), 1000), 'right')
  assert.equal(drawerSideFromTrigger(triggerAt(900), 1000), 'left')
  assert.equal(drawerSideFromTrigger(null, 1000), 'right')
})

test('只在点击抽屉与原触发按钮之外时请求关闭', () => {
  const drawerChild = {}
  const triggerChild = {}
  const outside = {}
  const drawer = { contains: target => target === drawerChild }
  const trigger = { contains: target => target === triggerChild }

  assert.equal(pointerIsOutsideDrawer({ target: drawerChild }, drawer, trigger), false)
  assert.equal(pointerIsOutsideDrawer({ target: triggerChild }, drawer, trigger), false)
  assert.equal(pointerIsOutsideDrawer({ target: outside }, drawer, trigger), true)
})

test('点击由抽屉内下拉框传送到 body 的浮层时不关闭抽屉', () => {
  const option = {}
  const floatingLayer = {
    matches: selector => selector === '[data-drawer-interactive-layer]',
  }
  const drawer = { contains: () => false }
  const trigger = { contains: () => false }
  const event = {
    target: option,
    composedPath: () => [option, floatingLayer, {}],
  }

  assert.equal(pointerIsOutsideDrawer(event, drawer, trigger), false)
})
