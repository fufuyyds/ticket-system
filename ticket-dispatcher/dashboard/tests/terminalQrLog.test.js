import assert from 'node:assert/strict'
import { test } from 'node:test'

import { formatWorkerLogSegments } from '../src/terminalLog.js'

const qrLines = [
  '█▀▀▀▀▀▀▀███▀██▀▀████▀███▀▀▀█▀▀▀▀▀▀███▀▀██▀█▀▀▀▀▀▀▀█',
  '█ █▀▀▀█ █▄▀▀▄ ▄ ▀█▄█▀▀ ▄▄▀█ █▀██ ▀▄█▄▄█▄  █ █▀▀▀█ █',
  '█ █   █ █▄█▀▀▄▄▄▀█▄▀▄█ ▀▀  ▀▀█▄  █▄▄▄  █▄██ █   █ █',
  '█ ▀▀▀▀▀ █ ▄ █▀█ █▀█▀▄▀▄ █▀█ █▀█▀█▀▄ ▄ █ █▀█ ▀▀▀▀▀ █',
  '█▀▀▀▀▀█▀▀▀▀▀▀▄ █ ▀  █▀  ▀▀▀ ▀▄█▄ ▄▄▀  █▀█ ▀█▀█▀█▀██',
  '█▀▀▄ █ ▀▀▄█  █▄█▀██▀ █▄█▀  ▀▀▀▀▄█▄▀█▄  ▀█▀▄    █▀ █',
  '██▄▄█▀▄▀ ▄ ▀█▀▄█ █▄ █▄▀▀▀▀▀███▄█▀▄█  ▀▀▀▀▀█▄▀▄█▀█▄█',
  '▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀',
]

test('实时日志把连续终端二维码横条识别为独立二维码图形', () => {
  const entries = [
    { line: '请扫描以下终端二维码完成支付:' },
    ...qrLines.map(line => ({ line })),
    { line: '等待支付结果' },
  ]

  const segments = formatWorkerLogSegments(entries, true)

  assert.deepEqual(segments.map(segment => segment.type), ['text', 'qr', 'text'])
  assert.equal(segments[0].text, '请扫描以下终端二维码完成支付:')
  assert.equal(segments[1].width, 59)
  assert.equal(segments[1].height, 24)
  assert.match(segments[1].path, /^M/)
  assert.equal(segments[2].text, '等待支付结果')
})

test('普通实时日志保持原有文本格式', () => {
  assert.deepEqual(
    formatWorkerLogSegments([{ line: '第一行' }, { line: '第二行' }], true),
    [{ type: 'text', text: '第一行\n第二行' }],
  )
})
