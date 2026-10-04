import assert from 'node:assert/strict'
import test from 'node:test'

import { isTicketSelectable } from '../src/ticketAvailability.js'

test('已售罄票档保持可选', () => {
  const screen = { selectable: true, sale_flag_number: 4 }
  const sku = { selectable: true, sale_flag_number: 8 }

  assert.equal(isTicketSelectable(screen, sku), true)
})

test('资格限制票档仍不可选', () => {
  const screen = { selectable: true, sale_flag_number: 2 }
  const sku = { selectable: false, sale_flag_number: 4 }

  assert.equal(isTicketSelectable(screen, sku), false)
})
