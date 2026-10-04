import test from 'node:test'
import assert from 'node:assert/strict'
import { purchaseLimitText, saleStatusText, ticketPriceText } from '../src/cppTicketDisplay.js'

const ticket = {
  price: 15800,
  sale_start: 1786878000000,
  sale_end: 1787328000000,
  purchase_limit: 2,
  remaining: 2,
}

test('CPP 毫秒时间戳显示为中国时区开售时间而不是原始数字', () => {
  const text = saleStatusText(ticket, 1786800000000)
  assert.match(text, /8[月/]16(?:日)?\s*19:00 开售/)
  assert.doesNotMatch(text, /1786878000000/)
})

test('CPP 票档按开售时间和余票显示销售状态', () => {
  assert.equal(saleStatusText(ticket, 1786900000000), '售票中')
  assert.equal(saleStatusText({ ...ticket, remaining: 0 }, 1786900000000), '已售罄')
  assert.equal(saleStatusText(ticket, 1787400000000), '已结束')
})

test('CPP 票档显示价格和账号限购数量', () => {
  assert.equal(ticketPriceText(ticket), '¥158')
  assert.equal(purchaseLimitText(ticket), '限购 2')
})
