import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const revenue = readFileSync(resolve(dashboardRoot, 'src/components/RevenueCenter.vue'), 'utf8')

function functionSource(source, name) {
  const start = source.indexOf(`function ${name}(`)
  assert.notEqual(start, -1, `missing ${name}`)
  const open = source.indexOf('{', start)
  let depth = 0
  for (let index = open; index < source.length; index += 1) {
    if (source[index] === '{') depth += 1
    if (source[index] === '}') depth -= 1
    if (depth === 0) return source.slice(start, index + 1)
  }
  throw new Error(`unterminated ${name}`)
}

test('实际收益金额允许填写零元', () => {
  const actualAmountDraft = { value: 0 }
  const actualAmountError = { value: '' }
  const validate = new Function(
    'actualAmountDraft',
    'actualAmountError',
    `${functionSource(revenue, 'validateActualAmount')}; return validateActualAmount()`,
  )

  assert.equal(validate(actualAmountDraft, actualAmountError), true)
  assert.equal(actualAmountError.value, '')
})

test('清除图片操作使用可读文字和足够大的点击区域', () => {
  const styles = revenue.slice(
    revenue.indexOf('.evidence-meta'),
    revenue.indexOf('.note-count'),
  )
  assert.match(styles, /\.evidence-meta button \{[^}]*min-height:44px;/)
  assert.match(styles, /\.evidence-meta button \{[^}]*font-size:12px;/)
})
