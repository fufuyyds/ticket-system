import assert from 'node:assert/strict'
import test from 'node:test'

import { ticketTargetText } from '../src/ticketDisplay.js'

test('目标票务不会重复展示 label 已包含的场次和票档', () => {
  const text = ticketTargetText({
    label: '上海·Knight骑音幻响Anisong Summer LIVE 2026-08-01 周六 18:30 单人预售票',
    screen_name: '2026-08-01 周六 18:30',
    sku_desc: '单人预售票',
  })

  assert.equal(
    text,
    '上海·Knight骑音幻响Anisong Summer LIVE · 2026-08-01 周六 18:30 · 单人预售票',
  )
})

test('旧 label 同时包含销售日期时也只展示一次日期', () => {
  const text = ticketTargetText({
    label: '上海·Knight骑音幻响Anisong Summer LIVE 2026-08-01 2026-08-01 周六 18:30 单人预售票',
    screen_name: '2026-08-01 周六 18:30',
    sku_desc: '单人预售票',
    assign_body: { sale_date: '2026-08-01' },
  })

  assert.equal(
    text,
    '上海·Knight骑音幻响Anisong Summer LIVE · 2026-08-01 周六 18:30 · 单人预售票',
  )
})

test('目标票务仍会补充 label 中不存在的场次和票档', () => {
  const text = ticketTargetText({
    label: '上海·Knight骑音幻响Anisong Summer LIVE',
    screen_name: '2026-08-01 周六 18:30',
    sku_desc: '单人预售票',
  })

  assert.equal(
    text,
    '上海·Knight骑音幻响Anisong Summer LIVE · 2026-08-01 周六 18:30 · 单人预售票',
  )
})
