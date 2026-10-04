import assert from 'node:assert/strict'
import { test } from 'node:test'

import { cleanCppLogLines } from '../src/cppTerminalLog.js'
import { cppWorkerLogEntries } from '../src/cppWorkerLogAdapter.js'
import { formatWorkerLogSegments } from '../src/terminalLog.js'

test('CPP 日志采用 Biliticket 同款终端清洗并保留普通文本', () => {
  assert.deepEqual(
    cleanCppLogLines([
      '\u001b[93m=== 请选择 ===\u001b[0m',
      '\uFFFD[93m=== 配置中已登录 ===\uFFFD[0m',
      '普通中文日志',
    ]),
    ['=== 请选择 ===', '=== 配置中已登录 ===', '普通中文日志'],
  )
})

test('CPP 连续开票倒计时只保留最新一条且不吞掉后续运行日志', () => {
  assert.deepEqual(
    cleanCppLogLines([
      '准备票务配置',
      '开票时间为: 2026-08-16 19:00:00, 距离开票还有:',
      '07:32:10',
      '开票时间为: 2026-08-16 19:00:00, 距离开票还有:',
      '07:32:09',
      '开票时间为: 2026-08-16 19:00:00, 距离开票还有: 07:32:08',
      '开始提交订单',
    ]),
    [
      '准备票务配置',
      '开票时间为: 2026-08-16 19:00:00, 距离开票还有: 07:32:08',
      '开始提交订单',
    ],
  )
})

test('CPP 原生回车覆盖的倒计时保留开票信息并在同一行显示', () => {
  assert.deepEqual(
    cleanCppLogLines([
      '=== 等待开票中 ===',
      '开票时间为: 2026-08-16 19:00:00, 距离开票还有:\r05:35:11',
    ]),
    [
      '=== 等待开票中 ===',
      '开票时间为: 2026-08-16 19:00:00, 距离开票还有: 05:35:11',
    ],
  )
})

test('CPP 任务日志适配为 B 站 WorkerConsole 的日志记录结构，不能渲染为空白', () => {
  const segments = formatWorkerLogSegments(cppWorkerLogEntries({
    lines: [
      '[ticket-dispatcher] cppticket 黑盒进程已拉起',
      '开票时间为: 2026-08-16 19:00:00, 距离开票还有:\r05:16:50',
    ],
  }))

  assert.deepEqual(segments, [{
    type: 'text',
    text: '[ticket-dispatcher] cppticket 黑盒进程已拉起\n开票时间为: 2026-08-16 19:00:00, 距离开票还有: 05:16:50',
  }])
})
