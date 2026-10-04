import assert from 'node:assert/strict'
import { test } from 'node:test'

import { reconcileCatalogSelection } from '../src/ticketCatalogSelection.js'


test('目录移除当前票务后清空旧项目、场次、票档和配置', () => {
  const previous = {
    projectId: '1004021',
    eventName: '已移除票务',
    eventIdBind: 1,
    screens: [{ screen_id: 10, skus: [{ sku_id: 101 }] }],
    salesDates: [{ date: '2026-08-05' }],
    configs: [{ screen_id: '10', sku_id: '101' }],
  }

  assert.deepEqual(reconcileCatalogSelection(previous, []), {
    projectId: '',
    eventName: '',
    eventIdBind: null,
    screens: [],
    salesDates: [],
    configs: [],
  })
})


test('目录仍包含当前票务时保留已经加载的场次', () => {
  const previous = {
    projectId: '1004021',
    eventName: '保留票务',
    eventIdBind: 1,
    screens: [{ screen_id: 10 }],
    salesDates: [],
    configs: [{ screen_id: '10' }],
  }

  assert.equal(
    reconcileCatalogSelection(previous, [{ project_id: 1004021 }]),
    previous,
  )
})
