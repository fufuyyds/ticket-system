import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const source = readFileSync(
  new URL('../src/components/RevenueCenter.vue', import.meta.url),
  'utf8',
)

function copyOrderRunner() {
  const body = source.match(
    /async function copyOrder\(value\) \{([\s\S]*?)\n\}\n\nasync function queryOrderPrices/,
  )?.[1]
  assert.ok(body, '应能提取收益中心实际使用的复制函数')
  return new Function(
    'value',
    'navigator',
    'document',
    'message',
    'messageType',
    'copiedOrderId',
    `return (async () => {${body}})()`,
  )
}

test('剪贴板接口拒绝时使用隐藏文本框完成订单号复制', async () => {
  let copiedValue = ''
  let fallbackCalls = 0
  const textarea = {
    value: '',
    style: {},
    setAttribute() {},
    select() { copiedValue = this.value },
    remove() {},
  }
  const document = {
    body: { appendChild() {} },
    createElement(tag) {
      assert.equal(tag, 'textarea')
      return textarea
    },
    execCommand(command) {
      assert.equal(command, 'copy')
      fallbackCalls += 1
      return true
    },
  }
  const navigator = {
    clipboard: { writeText: async () => { throw new Error('NotAllowedError') } },
  }
  const message = { value: '' }
  const messageType = { value: '' }
  const copiedOrderId = { value: '' }

  await copyOrderRunner()(
    '3316078993485012882',
    navigator,
    document,
    message,
    messageType,
    copiedOrderId,
  )

  assert.equal(fallbackCalls, 1)
  assert.equal(copiedValue, '3316078993485012882')
  assert.equal(message.value, '闲鱼订单号已复制。')
  assert.equal(messageType.value, 'info')
  assert.equal(copiedOrderId.value, '3316078993485012882')
})

test('订单号使用清晰的无衬线数字字体并在按钮上显示复制结果', () => {
  assert.match(source, /font-family:Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif;/)
  assert.doesNotMatch(source, /\.order-strip code \{[^}]*font-family:ui-monospace/)
  assert.match(source, /copiedOrderId === String\(row\.xianyu_order_id\) \? '已复制' : '复制'/)
  assert.match(source, /\.strip-id button\.copied/)
})
